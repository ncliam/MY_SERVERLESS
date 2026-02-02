from flask import Blueprint, request, jsonify
from models.product import Product
from models.order import SalesOrder

facebook_bp = Blueprint('facebook_bp', __name__)

@facebook_bp.route('/facebook/webhook', methods=['POST'])
def facebook_webhook():
    try:
        req = request.get_json(force=True)
        action = req.get("queryResult", {}).get("action", "")
        if action == 'product.search':
            return product_search(req)
        elif action == 'product.confirm':
            return update_cart(req)  # Pass postback payload or query text
        elif action == 'order.summary':
            return view_order(req)
        elif action == 'order.confirm':
            return confirm_order(req)
        else:
            return {"fulfillmentText": 'Xin lỗi, tôi chưa hiểu nhu cầu của bạn.'}

    except Exception as e:
        return {"fulfillmentText": f"Lỗi: {e}"}


def product_search(req):
    parameters = req.get("queryResult", {}).get("parameters", {})
    quantity = parameters.get('number') or 1
    keyword = parameters.get('any') or ''

    # Fetch products using FireO
    products = []
    docs = Product.collection.filter("keywords", "array_contains", keyword).fetch()
    products = [doc for doc in docs]
    if not len(products):
        return {"fulfillmentText": f"Xin lỗi, không tìm thấy sản phẩm '{keyword}'."}

    return {
      "fulfillmentMessages": [
        {
          "payload": {
            "facebook": {
              "attachment": {
                "type": "template",
                "payload": {
                  "template_type": "generic",
                  "elements": [
                    {
                      "title": f"{product.sku} - {product.name}",
                      "subtitle": f"Price: ${product.unitprice} - Quantity: {quantity}",
                      "image_url": product.image_url,
                      "buttons": [{
                          "type": "postback",
                          "title": "Confirm",
                          "payload": f"CART|{product.sku}|{quantity}"
                        }]
                    }
                  for product in products]
                }
              }
            }
          }
        }
      ]
    }


def update_cart(req):
    # Extract postback payload from Facebook Messenger
    postback_payload = (
        req.get("originalDetectIntentRequest", {})
        .get("payload", {})
        .get("data", {})
        .get("postback", {})
        .get("payload", None)
    )

    # If it's a button click with payload, override query text
    postback = postback_payload if postback_payload else req.get("queryResult", {}).get("queryText", "")
    postback_err = False
    try:
        # Ensure the payload format is valid
        if not postback or "|" not in postback:
            postback_err = True

        parts = postback.split("|")
        if len(parts) != 3 or parts[0] != "CART":
            postback_err = True

        if postback_err:
            raise Exception('Có lỗi với giá trị lựa chọn')

        sku, quantity = parts[1], parts[2]
        quantity = float(quantity)
        product = Product.get_product_by_sku(sku)
        if not product:
            return {"fulfillmentText": f"Không tìm thấy sản phẩm có SKU {sku}"}

        sender_id = req.get("originalDetectIntentRequest", {}).get("payload", {}).get("data", {}).get("sender", {}).get("id")
        if not sender_id:
            return {"fulfillmentText": "Chúng tôi đang không định danh được tài khoản Facebook của bạn. Hãy thử lại."}

        order = SalesOrder.get_cart_order(sender_id)
        order.update_cart(product, product.unitprice, quantity)

        return {
          "fulfillmentMessages": [
            {
              "payload": {
                "facebook": {
                  "text": f"Giỏ hàng đã có {quantity} sản phẩm {sku} - {product.name}. Bạn muốn làm gì tiếp theo?",
                  "quick_replies": [
                    {
                      "content_type": "text",
                      "title": "🛒 Xem đơn hàng",
                      "payload": "VIEW_ORDER"
                    },
                    {
                      "content_type": "text",
                      "title": "🛍 Tiếp tục mua",
                      "payload": "BUY_PRODUCT"
                    }
                  ]
                }
              }
            }
          ]
        }

    except Exception as e:
        return {"fulfillmentText": f"Lỗi: {e}"}


def view_order(req):
    sender_id = req.get("originalDetectIntentRequest", {}).get("payload", {}).get("data", {}).get("sender", {}).get(
        "id")
    if not sender_id:
        return {"fulfillmentText": "Chúng tôi đang không định danh được tài khoản Facebook của bạn. Hãy thử lại."}
    order = SalesOrder.get_cart_order(sender_id)
    lines = order.get_order_lines()
    lines_text = [f"{line.product.name}({line.product.sku}) - {line.quantity} x ${line.price:.2f}" for line in lines]
    lines_text = "\n".join(lines_text)

    return {
        "fulfillmentMessages": [
            {
                "platform": "FACEBOOK",
                "payload": {
                    "facebook": {
                        "attachment": {
                            "type": "template",
                            "payload": {
                                "template_type": "generic",
                                "elements": [
                                    {
                                        "title": f"💰 Tổng tiền: ${order.total_amount}",
                                        "subtitle": lines_text,
                                        "buttons": [
                                            {
                                                "type": "postback",
                                                "title": "Xác nhận đặt hàng",
                                                "payload": "CONFIRM_ORDER"
                                            }
                                        ]
                                    },
                                ]
                            }
                        }
                    }
                }
            }
        ]
    }


def confirm_order(req):
    sender_id = req.get("originalDetectIntentRequest", {}).get("payload", {}).get("data", {}).get("sender", {}).get(
        "id")
    if not sender_id:
        return {"fulfillmentText": "Chúng tôi đang không định danh được tài khoản Facebook của bạn. Hãy thử lại."}

    order = SalesOrder.get_cart_order(sender_id)
    lines = order.get_order_lines()
    if len(lines):
        order.status = 'confirm'
        order.save()

    return {"fulfillmentText": "Xin cảm ơn. Đơn hàng của bạn đang được xử lý."}
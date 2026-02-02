import requests
import datetime
from flask import Blueprint, request, jsonify
from models import model_registry
from utils import calculate_hmac_sha256, verify_signature, order_notify, order_enqueue
from werkzeug.exceptions import BadRequest, Unauthorized, MethodNotAllowed


def get_zalo_user(access_token):
    system_config = model_registry.Configuration.collection.filter().get()
    api_url = system_config.zalo_api_proxy or 'https://graph.zalo.me/v2.0'
    response = requests.request("GET", f"{api_url}/me?access_token={access_token}").json()
    if response.get('error', 0):
        return False
    return str(response.get('id'))


def get_zalo_protected_data(access_token, token):
    system_config = model_registry.Configuration.collection.filter().get()
    api_url = system_config.zalo_api_proxy or 'https://graph.zalo.me/v2.0'
    secret_key = system_config.zalo_secret_key or 'dummy'
    response = requests.request("GET", f"{api_url}/me/info?access_token={access_token}&code={token}&secret_key={secret_key}").json()
    return response


laundry_bp = Blueprint('laundry_bp', __name__)


@laundry_bp.route('/laundry/stations', methods=['GET'])
def laundry_stations():
    docs = model_registry.Shop.collection.filter("active", "==", True).fetch()
    records = []
    for doc in docs:
        record = doc.toJson()
        records.append(record)

    # Lấy toạ độ của khách hàng
    result = {
        'data': records,
    }
    access_token = request.headers.get("X-Zalo-AccessToken", False)
    location_token = request.headers.get("X-Zalo-LocationToken", False)
    if access_token and location_token:
        protected_data = get_zalo_protected_data(access_token, location_token)
        if not protected_data.get('error', 0):
            latitude = protected_data.get('data', {}).get('latitude', '')
            longitude = protected_data.get('data', {}).get('longitude', '')
            result.update({
                'customer_location': {
                    'lat': latitude,
                    'lng': longitude,
                }
            })

    return result


@laundry_bp.route('/laundry/banners', methods=['GET'])
def laundry_banner():
    docs = model_registry.Banner.collection.fetch()
    return [doc.image_url for doc in docs]


@laundry_bp.route('/laundry/categories', methods=['GET'])
def laundry_categories():
    docs = model_registry.Category.collection.filter("active", "==", True).fetch()
    records = []
    for doc in docs:
        record = doc.toJson()
        records.append(record)
    return records


@laundry_bp.route('/laundry/delivery_rules', methods=['GET'])
def laundry_delivery_rules():
    rule_doc = model_registry.Rules.collection.filter().get()
    return { "data": rule_doc.rules }


@laundry_bp.route('/laundry/products', methods=['GET'])
def laundry_products():
    docs = model_registry.Product.collection.filter("active", "==", True).fetch()
    records = []
    for doc in docs:
        record = doc.toJson()
        records.append(record)
    return records


@laundry_bp.route('/laundry/orders', methods=['GET','POST'])
def laundry_orders():
    # GET & CREATE ORDER
    access_token = request.headers.get("X-Zalo-AccessToken", 'dummy')
    zalo_user_id = get_zalo_user(access_token)
    print(zalo_user_id)
    if request.method == 'GET':
        if not zalo_user_id:
            return []
        docs = model_registry.SalesOrder.collection.filter("customer_id", "==", zalo_user_id).fetch()
        return [doc.toJson() for doc in docs]

    elif request.method == 'POST':
        phone_token = request.headers.get("X-Zalo-PhoneToken", 'dummy')
        if not access_token or not phone_token:
            raise Unauthorized("Không có thông tin xác thực người dùng")

        protected_data = get_zalo_protected_data(access_token, phone_token)
        if protected_data.get('error', 0):
            raise BadRequest("Không thể xác thực số điện thoại")
        customer_phone = protected_data.get('data', {}).get('number', '')

        data = request.json  # Lấy dữ liệu từ request body
        delivery = data['delivery']
        shop_ref = "shops/%s" % delivery['station']['ref']
        shop = model_registry.Shop.collection.get(shop_ref)
        deliveryMode = delivery['mode']
        delivery_address = {
            "type": deliveryMode,
        }
        if deliveryMode == 'shipping':
            delivery_address.update(delivery.get('address', {}))
        else:
            delivery_address.update(shop.toJson())

        order = model_registry.SalesOrder(
            customer_id=zalo_user_id,
            customer_phone=customer_phone,
            shop_ref=shop,
            delivery_mode=deliveryMode,
            delivery_address=delivery_address,
            status='pending'
        )
        order.save()
        for line in data['lines']:
            product_ref = "items/%s" % line['product_ref']
            product = model_registry.Product.collection.get(product_ref)
            order_line = model_registry.SalesOrderLine(parent=order.key, product_ref=product)
            order_line.price = product.price
            order_line.quantity = line['quantity']
            order_line.detail = product.name
            order_line.save()
        order.ready = True
        order.update_total()
        # Create task to submit this order to shop
        system_config = model_registry.Configuration.collection.filter().get()
        order_enqueue(order.id, system_config.zalo_secret_key)
        return jsonify({"message": "POST: Tạo đơn hàng mới", "data": data})
    else:
        raise MethodNotAllowed("Method not allowed")


@laundry_bp.route("/laundry/order/notify", methods=["GET","POST"])
def order_ipn():
    shop_order_info = {
        "notify_header": dict(request.headers),
        "notify_payload": request.get_json(),
    }
    system_config = model_registry.Configuration.collection.filter().get()
    order_notify(shop_order_info, system_config.zalo_secret_key)
    return jsonify({"message": "Notification Received"}), 200


@laundry_bp.route("/laundry/user_withdraw", methods=["GET","POST"])
def user_withdraw():
    return jsonify({"message": "Done"}), 200


# TASK HANDLER
@laundry_bp.route("/laundry/order/submit", methods=["POST"])
def order_submit():
    """Handles Google Cloud Task for order synchronization."""
    # Parse the task payload
    payload = request.get_json()
    received_signature = request.headers.get("X-Signature")
    if not payload or not received_signature:
        raise BadRequest("Missing payload or signature")

    system_config = model_registry.Configuration.collection.filter().get()
    zalo_secret = system_config.zalo_secret_key or 'dummy'

    # Verify the signature
    if not verify_signature(payload, received_signature, zalo_secret):
        raise BadRequest("Invalid signature")

    # Perform your task logic here
    doc_id = payload.get("docId")
    if not doc_id:
        raise BadRequest("Missing document ID")

    order_id = "orders/%s" % doc_id
    order_rec = model_registry.SalesOrder.collection.get(order_id)
    if order_rec:
        order_rec.submit()

    return jsonify({"message": "Submit successfully"}), 200


# TASK HANDLER
@laundry_bp.route("/laundry/order/sync", methods=["POST"])
def order_sync():
    """Handles Google Cloud Task for order synchronization."""
    # Parse the task payload
    payload = request.get_json()
    received_signature = request.headers.get("X-Signature")
    if not payload or not received_signature:
        raise BadRequest("Missing payload or signature")

    system_config = model_registry.Configuration.collection.filter().get()
    zalo_secret = system_config.zalo_secret_key or 'dummy'

    # Verify the signature
    if not verify_signature(payload, received_signature, zalo_secret):
        raise BadRequest("Invalid signature")

    # HARCODE FOR SAPO
    sapo_order_id = payload['notification']['notify_payload']['id']

    order_rec = model_registry.SalesOrder.collection.filter("shop_order_id",'==',str(sapo_order_id)).get()
    if order_rec:
        order_rec.sync()

    return jsonify({"message": "Task completed successfully"}), 200



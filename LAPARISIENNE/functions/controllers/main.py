import requests
from flask import Blueprint, request, jsonify
from models import model_registry
from utils import calculate_hmac_sha256, generate_signature, verify_signature, order_notify, order_enqueue
from werkzeug.exceptions import BadRequest, MethodNotAllowed
from auth import require_auth, session_info, verify_firebase_token


def get_zalo_protected_data(access_token, token):
    system_config = model_registry.Configuration.collection.filter().get()
    api_url = system_config.zalo_api_proxy or 'https://graph.zalo.me/v2.0'
    secret_key = system_config.zalo_secret_key or 'dummy'
    response = requests.request("GET", f"{api_url}/me/info?access_token={access_token}&code={token}&secret_key={secret_key}").json()
    return response


def create_signed_session(session_data, system_config):
    """Create session with signature and optional enrichment"""
    # Enrich user data if endpoint is configured
    if system_config.enrich_endpoint:
        phone = session_data.get('customer_phone', '')
        email = session_data.get('customer_email', '')
        enrich_payload = {
            'phone': phone,
            'email': email
        }
        try:
            enrich_info = requests.post(system_config.enrich_endpoint, json=enrich_payload).json()
            session_data.update(enrich_info)
        except:
            pass

    # Generate signature for session
    data_signature = generate_signature(session_data, system_config.zalo_secret_key)
    session_data.update({'signature': data_signature})
    return session_data


api_bp = Blueprint('api_bp', __name__)

@api_bp.route('/shop/authenticate', methods=['POST'])
def shop_authenticate():
    system_config = model_registry.Configuration.collection.filter().get()

    # Check for Zalo authentication
    access_token = request.headers.get("X-Zalo-AccessToken", False)
    phone_token = request.headers.get("X-Zalo-PhoneToken", False)
    if access_token and phone_token:
        protected_data = get_zalo_protected_data(access_token, phone_token)

        if not protected_data.get('error', 0):
            phone_num = protected_data['data']['number']
            session_data = {
                'customer_phone': phone_num,
                'property_product_pricelist': [0, 'standard_price']
            }
            return create_signed_session(session_data, system_config)

    # Check for Firebase authentication
    firebase_user = verify_firebase_token()
    if firebase_user:
        session_data = {
            'customer_phone': firebase_user.get('phone_number', ''),
            'customer_email': firebase_user.get('email', ''),
            'customer_uid': firebase_user.get('uid', ''),
            'property_product_pricelist': [0, 'standard_price']
        }
        return create_signed_session(session_data, system_config)

    return {}


@api_bp.route('/shop/stations', methods=['GET'])
def shop_stations():
    docs = model_registry.Shop.collection.filter("active", "==", True).fetch()
    records = []
    for doc in docs:
        record = doc.toJson()
        records.append(record)
    
    return {
        'data': records,
    }


@api_bp.route('/shop/banners', methods=['GET'])
def shop_banner():
    docs = model_registry.Banner.collection.fetch()
    return [doc.image_url for doc in docs]


@api_bp.route('/shop/categories', methods=['GET'])
def shop_categories():
    docs = model_registry.Category.collection.fetch()
    records = []
    for doc in docs:
        record = doc.toJson()
        records.append(record)
    return records


@api_bp.route('/shop/delivery_rules', methods=['GET'])
def shop_delivery_rules():
    # rule_doc = model_registry.Rules.collection.filter().get()
    rules = [] #rule_doc.rules
    return { "data": rules }


@api_bp.route('/shop/products', methods=['GET'])
def shop_products():
    docs = model_registry.Product.collection.filter("active", "==", True).fetch()
    records = []
    for doc in docs:
        record = doc.toJson()
        records.append(record)
    return records


@api_bp.route('/shop/orders', methods=['GET','POST'])
@require_auth()
def shop_orders():
    session = session_info() or {}
    customer_phone = session.get('customer_phone', '')
    customer_email = session.get('customer_email', '')

    if request.method == 'GET':
        # Query by phone OR email depending on what's available
        if customer_phone:
            docs = model_registry.SalesOrder.collection.filter("customer_phone", "==", customer_phone).fetch()
        elif customer_email:
            docs = model_registry.SalesOrder.collection.filter("customer_email", "==", customer_email).fetch()
        else:
            return []
        return [doc.toJson() for doc in docs]

    elif request.method == 'POST':
        data = request.json  # Lấy dữ liệu từ request body
        delivery = data['delivery']
        shop = delivery['station']
        customer = data.get('customer', session)
        deliveryMode = delivery['mode']
        delivery_address = {
            "type": deliveryMode,
        }
        if deliveryMode == 'shipping':
            delivery_address.update(delivery.get('address', {}))
        else:
            delivery_address.update(shop)

        order = model_registry.SalesOrder(
            customer=customer,
            customer_phone=customer_phone,
            customer_email=customer_email,
            shopInfo=shop,
            delivery_mode=deliveryMode,
            delivery_address=delivery_address,
            status='pending'
        )
        order.save()
        for line in data['lines']:
            order_line = model_registry.SalesOrderLine(parent=order.key, product_info=line['product'])
            order_line.unitprice = line['unitprice']
            order_line.quantity = line['quantity']
            order_line.detail = line.get('detail')
            order_line.comboSelections = line.get('comboSelections', [])
            order_line.save()
        order.ready = True
        order.update_total()

        # Send order to Kafka synchronously (fast operation)
        order_json = order.toJson()

        try:
            from utils import send_order_to_kafka
            kafka_success = send_order_to_kafka(order_json)
            if kafka_success:
                print(f"Order {order_json.get('id')} sent to Kafka successfully")
        except Exception as e:
            # Log error but don't fail the request
            print(f"Error sending order to Kafka: {e}")

        # Return response
        return jsonify({"message": "POST: Tạo đơn hàng mới", "data": order_json})
    else:
        raise MethodNotAllowed("Method not allowed")
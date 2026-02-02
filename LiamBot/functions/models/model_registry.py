from fireo import models, fields
import requests
import json
import base64


class Configuration(models.Model):
    config_dictionary = fields.MapField()
    class Meta:
        # FireO uses this Meta class to map to a Firestore collection
        collection_name = "configs"


class Category(models.Model):
    # Define the fields for the 'products' collection
    odoo_id = fields.NumberField()
    name = fields.TextField()
    sequence = fields.NumberField()
    image = fields.TextField()
    active = fields.BooleanField()

    class Meta:
        # FireO uses this Meta class to map to a Firestore collection
        collection_name = "categories"

    def toJson(self):
        return {
            "ref": self.id,
            "id": self.odoo_id,
            "name": self.name,
            "image": self.image or False
          }


class Product(models.Model):
    odoo_id = fields.NumberField()
    name = fields.TextField()
    category_id = fields.NumberField()
    price = fields.NumberField()
    originalPrice = fields.NumberField()
    image = fields.TextField()
    detail = fields.TextField()
    sku = fields.TextField()
    active = fields.BooleanField()

    class Meta:
        # FireO uses this Meta class to map to a Firestore collection
        collection_name = "items"

    def toJson(self):
        return {
            "ref": self.id,
            "id": self.odoo_id,
            "categoryId": self.category_id or False,
            "name": self.name,
            "price": self.price,
            "originalPrice": self.originalPrice,
            "image": self.image or False,
            "detail": self.detail,
            "sku": self.sku
        }

    @classmethod
    def get_product_by_sku(cls, sku):
        product = Product.collection.filter("sku", "==", sku).get()
        return product


class Shop(models.Model):
    # Define the fields for the 'products' collection
    odoo_id = fields.NumberField()
    name = fields.TextField()
    image = fields.TextField()
    address = fields.TextField()
    location = fields.MapField()
    uuid = fields.TextField()
    provider = fields.TextField()
    api_endpoint = fields.TextField()
    api_key = fields.TextField()
    api_secret = fields.TextField()
    active = fields.BooleanField()

    class Meta:
        # FireO uses this Meta class to map to a Firestore collection
        collection_name = "shops"

    def toJson(self):
        return {
            "ref": self.id,
            "id": self.odoo_id,
            "name": self.name,
            "image": self.image or False,
            "address": self.address,
            "location": self.location
        }


class SalesOrder(models.Model):
    customer_id = fields.TextField()
    customer_phone = fields.TextField()
    shop_ref = fields.ReferenceField(Shop)
    delivery_mode = fields.TextField()
    delivery_address = fields.MapField()
    status = fields.TextField(default="draft")
    payment_status = fields.TextField(default="pending")
    create_at = fields.TextField()
    delivery_at = fields.TextField()
    total_amount = fields.NumberField(default=0.0)
    ready = fields.BooleanField(default=False)
    shop_order_id = fields.TextField()
    shop_order_no = fields.TextField()

    class Meta:
        collection_name = "orders"

    def toJson(self):
        return {
            "id": self.id,
            "status": self.status,
            "paymentStatus": self.payment_status,
            "createdAt": False,
            "receivedAt": False,
            "items": [line.toJson()  for line in self.get_order_lines()],
            "delivery": self.delivery_address,
            "station": self.shop_ref.toJson(),
            "total": self.total_amount,
            "note": "",
            "shop_order_no": self.shop_order_no
        }

    def update_total(self):
        """Recalculate total amount from order lines."""
        self.total_amount = sum(line.subtotal for line in self.get_order_lines())
        self.update()

    def get_order_lines(self):
        """Fetch all order lines associated with this order"""
        order_lines = SalesOrderLine.collection.parent(self.key).fetch()
        return list(order_lines)

    def submit(self):
        if self.shop_order_no:
            return

        """Generate a Basic Auth token from username and password."""
        # Combine username and password with a colon
        credentials = f"{self.shop_ref.api_key}:{self.shop_ref.api_secret}"

        # Encode the credentials in Base64
        encoded_credentials = base64.b64encode(credentials.encode()).decode()
        order_lines = list(self.get_order_lines())
        line_items = []
        totalDiscount = 0
        discount_applications = []
        for index, line in enumerate(order_lines):
            item = {
                "sku": line.product_ref.sku,
                "title": line.product_ref.name,
                "price": line.product_ref.price,
                "quantity": line.quantity
            }
            if line.product_ref.originalPrice and line.product_ref.originalPrice > line.product_ref.price:
                discount_amount = (line.product_ref.originalPrice - line.product_ref.price) * line.quantity
                discount_applications.append({
                    "type": "manual",
                    "value": discount_amount,
                    "max_value": False,
                    "value_type": "fixed_amount",
                    "allocation_method": "each",
                    "target_selection": "explicit",
                    "target_type": "line_item",
                    "discount_class": "product",
                    "title": "Tùy chỉnh",
                    "description": False,
                    "code": "Tùy chỉnh",
                    "index": index,
                    "price_rule_id": False
                })
                totalDiscount += discount_amount
                # item['price'] = line.product_ref.originalPrice
                # item['discount_allocations'] = {
                #     "amount": discount_amount,
                #     "discount_application_index": index
                # }

            line_items.append(item)

        order_data = {
            "phone": self.customer_phone,
            "line_items": line_items,
            "currency": "VND"
        }
        # if totalDiscount > 0:
        #     order_data['discount_codes'] = [{"code":"test","amount":totalDiscount,"type":"fixed_amount"}]
        #     order_data['discount_applications'] = discount_applications

        if self.delivery_mode == 'shipping':
            delivery_address = self.delivery_address or {}
            order_data.update({
                "shipping_address": {
                    "address1": delivery_address.get('address', ''),
                    "first_name": delivery_address.get('name', ''),
                    "phone": delivery_address.get('phone', ''),
                },
                "note": delivery_address.get('deliveryAt', '') + delivery_address.get('toRoom', False) and ' mang tận phòng' or ''
            })
        payload = {
            "order": order_data
        }

        headers = {
            'Content-Type': 'application/json',
            'Authorization': f"Basic {encoded_credentials}",
        }
        url = f"{self.shop_ref.api_endpoint}/admin/orders.json"
        response = requests.request("POST", url, headers=headers, data=json.dumps(payload)).json()
        if not response.get('errors', False):
            self.shop_order_id = str(response['order']['id'])
            self.shop_order_no = str(response['order']['name'])
            self.payment_status = str(response['order']['financial_status'])
            slines = response['order']['line_items']
            for i in range(len(order_lines)):
                order_lines[i].shop_line_no = str(slines[i].get('id'))
                order_lines[i].save()
            self.save()

    def sync(self):
        if not self.shop_order_id:
            return

        """Generate a Basic Auth token from username and password."""
        # Combine username and password with a colon
        credentials = f"{self.shop_ref.api_key}:{self.shop_ref.api_secret}"
        # Encode the credentials in Base64
        encoded_credentials = base64.b64encode(credentials.encode()).decode()
        headers = {
            'Content-Type': 'application/json',
            'Authorization': f"Basic {encoded_credentials}",
        }
        url = f"{self.shop_ref.api_endpoint}/admin/orders/{self.shop_order_id}.json"
        response = requests.request("GET", url, headers=headers, data={}).json()

        if response.get('errors', False):
            return

        system_config = Configuration.collection.filter().get()
        undefined_sku = system_config.undefined_sku or 'UNDEFINED'
        undefined_product = Product.collection.filter("sku", '==', undefined_sku).get()
        order_info = response.get('order', {})
        order_status = order_info.get('status', False)
        financial_status = order_info.get('financial_status', False)
        self.payment_status = financial_status
        if order_status == 'closed':
            is_cancel = order_info.get('cancel_reason', False)
            self.status = is_cancel and 'cancelled' or 'completed'
        else:
            self.status = financial_status == "paid" and "paid" or "pending"

        new_lines = order_info.get('line_items', [])
        for nl in new_lines:
            order_line = SalesOrderLine.collection.parent(self.key).filter('shop_line_no', '==', str(nl['id'])).get()
            if not order_line:
                product = Product.collection.filter("sku", '==', nl['sku']).get() or undefined_product
                order_line = SalesOrderLine(parent=self.key, product_ref=product)
                order_line.shop_line_no = str(nl['id'])

            order_line.price = nl['discounted_unit_price']
            order_line.quantity = nl['current_quantity']
            order_line.detail = nl['title']
            order_line.save()

        self.update_total()


class SalesOrderLine(models.Model):
    product_ref = fields.ReferenceField(Product)
    price = fields.NumberField(default=0.0)
    quantity = fields.NumberField(default=1.0)
    subtotal = fields.NumberField(default=0.0)
    shop_line_no = fields.TextField()
    detail = fields.TextField()

    class Meta:
        collection_name = "order_lines"

    def toJson(self):
        product = self.product_ref
        return {
            "product": {
                "id": product.odoo_id,
                "name": product.name,
                "price": product.price,
                "originalPrice": product.originalPrice,
                "image": product.image,
                "category": {
                    "id": product.category_id
                },
                "detail": product.detail
            },
            "quantity": self.quantity,
            "unitprice": self.price,
            "detail": self.detail
        }
    def save(self):
        """Ensure subtotal is calculated before saving."""
        self.subtotal = self.price * self.quantity
        super().save()


class Banner(models.Model):
    image_url = fields.TextField()

    class Meta:
        # FireO uses this Meta class to map to a Firestore collection
        collection_name = "banners"


class Rules(models.Model):
    rules = fields.ListField()

    class Meta:
        # FireO uses this Meta class to map to a Firestore collection
        collection_name = "rule"
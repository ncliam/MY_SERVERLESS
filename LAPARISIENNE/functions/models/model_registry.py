from fireo import models, fields
from datetime import datetime
import pytz


class Configuration(models.Model):
    config_dictionary = fields.MapField()
    class Meta:
        # FireO uses this Meta class to map to a Firestore collection
        collection_name = "configs"


class Category(models.Model):
    # Define the fields for the 'products' collection
    id = fields.NumberField()
    name = fields.TextField()
    sequence = fields.NumberField()
    image = fields.TextField()
    active = fields.BooleanField()

    class Meta:
        # FireO uses this Meta class to map to a Firestore collection
        collection_name = "categories"

    def toJson(self):
        return {
            "id": self.id,
            "name": self.name,
            "image": self.image or False
        }


class Product(models.Model):
    id = fields.NumberField()
    name = fields.TextField()
    categoryId = fields.NumberField()
    price = fields.NumberField()
    originalPrice = fields.NumberField()
    image = fields.TextField()
    detail = fields.TextField()
    sku = fields.TextField()
    active = fields.BooleanField()
    priceLevels = fields.MapField()
    combo = fields.BooleanField()
    choices = fields.ListField()

    class Meta:
        # FireO uses this Meta class to map to a Firestore collection
        collection_name = "items"

    def toJson(self):
        priceLevels = {
            0: [{'price': self.price, 'min_qty': 1}]
        }
        if self.priceLevels:
            priceLevels.update(self.priceLevels)

        return {
            "id": self.id,
            "ref": self.id,
            "categoryId": self.categoryId or False,
            "name": self.name,
            "price": self.price,
            "originalPrice": self.originalPrice,
            "image": self.image or False,
            "detail": self.detail,
            "sku": self.sku,
            "priceLevels": priceLevels,
            "combo": self.combo,
            "choices": self.choices,
        }

    @classmethod
    def get_product_by_sku(cls, sku):
        product = Product.collection.filter("sku", "==", sku).get()
        return product


class Shop(models.Model):
    # Define the fields for the 'products' collection
    id = fields.NumberField()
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
            "id": self.id,
            "ref": self.id,
            "name": self.name,
            "image": self.image or False,
            "address": self.address,
            "location": self.location
        }


class SalesOrder(models.Model):
    customer = fields.MapField()
    customer_phone = fields.TextField()
    customer_email = fields.TextField()
    shopInfo = fields.MapField(Shop)
    delivery_mode = fields.TextField()
    delivery_address = fields.MapField()
    status = fields.TextField(default="draft")
    payment_status = fields.TextField(default="pending")
    create_at = fields.TextField()
    update_at = fields.TextField()
    delivery_at = fields.TextField()
    total_amount = fields.NumberField(default=0.0)
    ready = fields.BooleanField(default=False)
    shop_order_id = fields.TextField()
    shop_order_no = fields.TextField()
    lines = fields.ListField()

    class Meta:
        collection_name = "orders"

    def toJson(self):
        return {
            "id": self.id,
            "customer": self.customer,
            "customer_phone": self.customer_phone,
            "customer_email": self.customer_email if hasattr(self, 'customer_email') else '',
            "status": self.status,
            "paymentStatus": self.payment_status,
            "createdAt": self.create_at,
            "items": self.get_order_lines(),
            "delivery": self.delivery_address,
            "station": self.shopInfo,
            "total": self.total_amount,
            "note": "",
            "shop_order_no": self.shop_order_no
        }

    def save(self):
        vn_timezone = pytz.timezone('Asia/Ho_Chi_Minh')
        # Lấy thời gian hiện tại theo VN
        now_vn = datetime.now(vn_timezone)
        # In theo định dạng Việt Nam: dd/mm/yyyy HH:MM:SS
        formatted = now_vn.strftime('%d/%m/%Y %H:%M:%S')
        if not self.create_at:
            self.create_at = formatted
        self.updated_at = formatted
        super().save()

    def update_total(self):
        """Recalculate total amount from order lines."""
        self.total_amount = sum(line.get('subtotal', 0) for line in self.get_order_lines())
        self.update()

    def get_order_lines(self):
        """Fetch all order lines associated with this order"""
        lines = self.lines
        if not lines:
            order_lines = SalesOrderLine.collection.parent(self.key).fetch()
            lines = [line.toJson() for line in list(order_lines)]
        return lines


class SalesOrderLine(models.Model):
    product_info = fields.MapField()
    unitprice = fields.NumberField(default=0.0)
    quantity = fields.NumberField(default=1.0)
    subtotal = fields.NumberField(default=0.0)
    shop_line_no = fields.TextField()
    detail = fields.TextField()
    comboSelections = fields.ListField()

    class Meta:
        collection_name = "order_lines"

    def toJson(self):
        return {
            "product": self.product_info,
            "quantity": self.quantity,
            "unitprice": self.unitprice,
            "subtotal": self.subtotal,
            "detail": self.detail,
            "comboSelections": self.comboSelections if hasattr(self, 'comboSelections') and self.comboSelections else []
        }
    def save(self):
        """Ensure subtotal is calculated before saving."""
        self.subtotal = self.unitprice * self.quantity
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
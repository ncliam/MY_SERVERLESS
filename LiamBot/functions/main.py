from flask import Flask
from firebase_functions import https_fn
import firebase_admin
from firebase_admin import credentials
from utils import FIREBASE_LOCATION, FIREBASE_FUNCTION


# from controllers.facebook_controllers import facebook_bp
from controllers.laundry4life import laundry_bp
from flask_cors import CORS


# Initialize Firestore
cred = credentials.ApplicationDefault()
firebase_admin.initialize_app(cred)

# Initialize Flask App
app = Flask(__name__)
CORS(app)  # Allow all origins (for development)

# Register Blueprints
# app.register_blueprint(facebook_bp)
app.register_blueprint(laundry_bp)


def api_handler(req: https_fn.Request) -> https_fn.Response:
    with app.request_context(req.environ):
        return app.full_dispatch_request()

# Tạo 1 bản copy của hàm, gán tên động
handler = api_handler
handler.__name__ = FIREBASE_FUNCTION  # <== Đổi tên hàm trước khi export

globals()[FIREBASE_FUNCTION] = https_fn.on_request(region=FIREBASE_LOCATION)(handler)



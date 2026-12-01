from datetime import date
from decimal import Decimal

from apps.capital import services as capital
from apps.capital.models import CapitalTransaction, PaymentMethod
from apps.catalogue.models import Brand, Category, Product, ProductVariant
from apps.parties.models import Customer, Supplier


def pm(name="Bank transfer"):
    return PaymentMethod.objects.get(name=name)


def fund(amount="500000", on=date(2026, 1, 1), method="Bank transfer"):
    capital.record_capital(CapitalTransaction(type="initial", txn_date=on, amount=Decimal(amount), payment_method=pm(method)))


def variant(name="Type-C cable", serial=False, price="199", reorder=2):
    cat, _ = Category.objects.get_or_create(name="Phones" if serial else "Accessories")
    brand, _ = Brand.objects.get_or_create(name="Generic")
    p = Product.objects.create(name=name, category=cat, brand=brand, track_serial=serial)
    return ProductVariant.objects.create(product=p, sale_price=Decimal(price), reorder_level=reorder)


def supplier(name="Delhi Mobile Traders"):
    return Supplier.objects.get_or_create(name=name)[0]


def customer(name="Ravi", phone="9876543210"):
    return Customer.objects.get_or_create(phone=phone, defaults={"name": name})[0]

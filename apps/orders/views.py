from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.catalogue.models import Category, ProductVariant
from apps.core.models import BusinessSettings
from apps.core.permissions import owner_required

from . import cart as cart_mod
from . import services
from .forms import CheckoutForm, OrderStatusForm
from .models import OnlineOrder


# ── Public ────────────────────────────────────────────────────

def shop(request):
    category_slug = request.GET.get("cat")
    categories = Category.objects.filter(show_online=True, deleted_at__isnull=True)
    variants = ProductVariant.objects.filter(
        deleted_at__isnull=True,
        product__show_online=True,
        product__deleted_at__isnull=True,
        qty_on_hand__gt=0,
    ).select_related("product", "product__category", "product__brand")
    if category_slug:
        variants = variants.filter(product__category__slug=category_slug)
    return render(request, "orders/shop.html", {
        "variants": variants,
        "categories": categories,
        "active_cat": category_slug,
        "business": BusinessSettings.load(),
        "cart_count": cart_mod.count(request.session),
    })


def product_detail(request, slug):
    variant = get_object_or_404(
        ProductVariant.objects.select_related("product", "product__category", "product__brand"),
        product__slug=slug,
        deleted_at__isnull=True,
        product__show_online=True,
        product__deleted_at__isnull=True,
    )
    return render(request, "orders/product_detail.html", {
        "variant": variant,
        "business": BusinessSettings.load(),
        "cart_count": cart_mod.count(request.session),
    })


@require_POST
def cart_add(request, variant_id):
    variant = get_object_or_404(ProductVariant, pk=variant_id, deleted_at__isnull=True)
    try:
        qty = max(1, int(request.POST.get("qty", 1)))
    except (ValueError, TypeError):
        qty = 1
    if variant.qty_on_hand <= 0:
        messages.error(request, f"{variant.label} is out of stock.")
        return redirect("orders:shop")
    cart_mod.add(request.session, variant.pk, qty)
    messages.success(request, f"Added {variant.label} to your cart.")
    return redirect(request.POST.get("next") or "orders:cart")


@require_POST
def cart_update(request):
    for key, val in request.POST.items():
        if key.startswith("qty_"):
            vid = key[4:]
            try:
                cart_mod.update(request.session, int(vid), int(val))
            except (ValueError, TypeError):
                pass
    return redirect("orders:cart")


@require_POST
def cart_remove(request, variant_id):
    cart_mod.remove(request.session, variant_id)
    return redirect("orders:cart")


def cart_view(request):
    items = cart_mod.lines(request.session)
    return render(request, "orders/cart.html", {
        "items": items,
        "total": cart_mod.total(request.session),
        "business": BusinessSettings.load(),
        "cart_count": len(items),
    })


def checkout(request):
    items = cart_mod.lines(request.session)
    if not items:
        return redirect("orders:shop")
    form = CheckoutForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            order = services.place_order(
                request.session,
                customer_name=form.cleaned_data["customer_name"],
                customer_phone=form.cleaned_data["customer_phone"],
                customer_address=form.cleaned_data["customer_address"],
                payment_type=form.cleaned_data["payment_type"],
                customer_note=form.cleaned_data["customer_note"],
            )
        except ValueError as e:
            form.add_error(None, str(e))
        else:
            return redirect("orders:confirmation", number=order.number)
    return render(request, "orders/checkout.html", {
        "form": form,
        "items": items,
        "total": cart_mod.total(request.session),
        "business": BusinessSettings.load(),
        "cart_count": len(items),
    })


def confirmation(request, number):
    order = get_object_or_404(OnlineOrder, number=number)
    return render(request, "orders/confirmation.html", {
        "order": order,
        "business": BusinessSettings.load(),
    })


# ── ERP ───────────────────────────────────────────────────────

@owner_required
def erp_orders_list(request):
    status_filter = request.GET.get("status", "")
    orders = OnlineOrder.objects.prefetch_related("lines")
    if status_filter:
        orders = orders.filter(status=status_filter)
    return render(request, "orders/erp_list.html", {
        "orders": orders,
        "status_filter": status_filter,
        "statuses": OnlineOrder.Status.choices,
    })


@owner_required
def erp_order_detail(request, pk):
    order = get_object_or_404(OnlineOrder.objects.prefetch_related("lines__variant__product"), pk=pk)
    form = OrderStatusForm(request.POST or None, instance=order)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"Order {order.number} updated to '{order.get_status_display()}'.")
        return redirect("orders:erp_list")
    return render(request, "orders/erp_detail.html", {"order": order, "form": form})

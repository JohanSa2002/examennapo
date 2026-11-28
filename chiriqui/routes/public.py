"""Páginas públicas: inicio, giras y promociones."""
from datetime import date

from flask import Blueprint, abort, g, render_template, request
from sqlalchemy import or_, select

from ..models import Promotion, Service, db

bp = Blueprint("public", __name__)


def _current_promotions():
    return db.session.scalars(
        select(Promotion).where(Promotion.active.is_(True), Promotion.end_date >= date.today())
        .order_by(Promotion.start_date)).all()


@bp.get("/")
def home():
    services = db.session.scalars(
        select(Service).where(Service.active.is_(True)).order_by(Service.id).limit(3)).all()
    return render_template("home.html", services=services,
                           promotions=_current_promotions()[:3])


@bp.get("/giras")
def tours():
    search = request.args.get("q", "").strip()[:80]
    statement = select(Service).where(Service.active.is_(True)).order_by(Service.name)
    if search:
        statement = statement.where(or_(Service.name.icontains(search, autoescape=True),
                                        Service.location.icontains(search, autoescape=True)))
    return render_template("tours.html", services=db.session.scalars(statement).all(),
                           search=search)


@bp.get("/giras/<int:service_id>")
def tour(service_id):
    service = db.get_or_404(Service, service_id)
    if not service.active and not (g.user and g.user.is_admin):
        abort(404)
    promotions = [p for p in _current_promotions() if p.service_id in (None, service.id)]
    return render_template("tour.html", service=service, promotions=promotions)


@bp.get("/promociones")
def promotions():
    return render_template("promotions.html", promotions=_current_promotions())

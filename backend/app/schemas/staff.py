from decimal import Decimal
from marshmallow import Schema, ValidationError, fields, validate, validates_schema


class StaffCreateSchema(Schema):
    full_name = fields.String(required=True, validate=validate.Length(min=2, max=120))
    username = fields.String(required=True, validate=validate.Length(min=3, max=80))
    email = fields.String(required=False, allow_none=True, validate=validate.Length(max=160))
    phone = fields.String(required=True, validate=validate.Length(min=10, max=20))
    address = fields.String(required=False, allow_none=True, validate=validate.Length(max=500))
    assigned_area = fields.String(
        required=False, allow_none=True, validate=validate.Length(max=120)
    )
    joining_date = fields.Date(required=True)
    is_active = fields.Boolean(load_default=True)
    can_record_payments = fields.Boolean(load_default=False)
    initial_password = fields.String(
        required=False, allow_none=True, validate=validate.Length(min=8, max=128)
    )


class StaffUpdateSchema(Schema):
    full_name = fields.String(validate=validate.Length(min=2, max=120))
    email = fields.String(allow_none=True, validate=validate.Length(max=160))
    phone = fields.String(validate=validate.Length(min=10, max=20))
    address = fields.String(allow_none=True, validate=validate.Length(max=500))
    assigned_area = fields.String(allow_none=True, validate=validate.Length(max=120))
    joining_date = fields.Date()
    is_active = fields.Boolean()
    can_record_payments = fields.Boolean()


class StaffAssignCustomersSchema(Schema):
    staff_id = fields.UUID(required=True)
    customer_ids = fields.List(
        fields.UUID(), required=True, validate=validate.Length(min=1, max=200)
    )
    effective_from = fields.Date(required=False, allow_none=True)
    notes = fields.String(required=False, allow_none=True, validate=validate.Length(max=255))


class StaffRouteAddItemSchema(Schema):
    customer_id = fields.UUID(required=True)
    position = fields.Integer(
        required=False, allow_none=True, validate=validate.Range(min=1, max=1000)
    )
    notes = fields.String(required=False, allow_none=True, validate=validate.Length(max=255))


class StaffRouteReorderSchema(Schema):
    item_ids = fields.List(
        fields.UUID(), required=True, validate=validate.Length(min=1, max=500)
    )


class StaffRouteStartSchema(Schema):
    date = fields.Date(required=False, allow_none=True)


class StaffRouteCompletionSchema(Schema):
    customer_id = fields.UUID(required=True)
    date = fields.Date(required=False, allow_none=True)
    is_completed = fields.Boolean(required=True)
    notes = fields.String(required=False, allow_none=True, validate=validate.Length(max=255))


class StaffRouteDeliverySchema(Schema):
    customer_id = fields.UUID(required=True)
    delivery_date = fields.Date(required=False, allow_none=True)
    session = fields.String(required=True, validate=validate.OneOf(["morning", "evening"]))
    entry_type = fields.String(
        required=True, validate=validate.OneOf(["REGULAR", "ADD", "NOT_TAKEN"])
    )
    quantity_litres = fields.Decimal(required=False, allow_none=True, places=3)
    quantity_ml = fields.Integer(
        required=False, allow_none=True, validate=validate.Range(min=0, max=100000)
    )
    notes = fields.String(required=False, allow_none=True, validate=validate.Length(max=255))

    @validates_schema
    def validate_entry_payload(self, data, **kwargs):
        entry_type = data.get("entry_type")
        qty_l = data.get("quantity_litres")
        qty_ml = data.get("quantity_ml")

        if entry_type == "ADD":
            has_l = qty_l is not None
            has_ml = qty_ml is not None
            if not has_l and not has_ml:
                raise ValidationError(
                    {"quantity_litres": ["Enter a positive quantity in liters for ADD delivery."]}
                )
            if has_l:
                if not qty_l.is_finite() or qty_l <= Decimal("0") or qty_l > Decimal("100"):
                    raise ValidationError(
                        {"quantity_litres": ["Quantity must be greater than 0 and at most 100 liters."]}
                    )
            elif qty_ml is not None and qty_ml <= 0:
                raise ValidationError(
                    {"quantity_ml": ["Quantity must be greater than 0 ml."]}
                )
        elif entry_type == "NOT_TAKEN":
            if (qty_l is not None and qty_l != Decimal("0")) or (
                qty_ml is not None and qty_ml != 0
            ):
                raise ValidationError(
                    {"quantity_litres": ["NOT_TAKEN delivery must have zero quantity."]}
                )

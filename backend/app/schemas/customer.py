from decimal import Decimal
from marshmallow import Schema, fields, validate, validates, validates_schema, ValidationError

STRICT_TEN_DIGIT_REGEX = r"^[0-9]{10}$"
STRICT_PHONE_ERROR = (
    "WhatsApp number must contain exactly 10 digits (0-9 only, no +91, spaces, or special characters)."
)


def _validate_positive_regular_qty(value: Decimal | None) -> None:
    if value is None:
        return
    if not value.is_finite() or value <= Decimal("0"):
        raise ValidationError(
            "Regular daily milk quantity must be greater than 0 liters."
        )
    if value > Decimal("100"):
        raise ValidationError(
            "Regular daily milk quantity cannot exceed 100 liters."
        )


class MilkTypeCreateSchema(Schema):
    code = fields.String(required=True, validate=validate.Length(min=2, max=32))
    name = fields.String(required=True, validate=validate.Length(min=2, max=80))
    default_price_per_litre = fields.Decimal(
        required=True, as_string=True, places=2, validate=validate.Range(min=1)
    )


class CustomerCreateSchema(Schema):
    full_name = fields.String(required=True, validate=validate.Length(min=2, max=120))
    whatsapp_number = fields.String(
        required=True,
        validate=validate.Regexp(STRICT_TEN_DIGIT_REGEX, error=STRICT_PHONE_ERROR),
    )
    email = fields.String(required=False, allow_none=True, validate=validate.Length(max=160))
    alternate_phone = fields.String(
        required=False, allow_none=True, validate=validate.Length(max=20)
    )
    address = fields.String(required=True, validate=validate.Length(min=3, max=500))
    area = fields.String(required=False, allow_none=True, validate=validate.Length(max=120))
    milk_type_id = fields.UUID(required=True)
    regular_milk_quantity_litres = fields.Decimal(
        required=True,
        allow_none=False,
        places=3,
        error_messages={
            "required": "Regular daily milk quantity (Liters) is required.",
            "null": "Regular daily milk quantity (Liters) is required.",
            "invalid": "Regular daily milk quantity must be a valid positive number.",
        },
    )
    price_per_litre = fields.Decimal(
        required=True, as_string=True, places=2, validate=validate.Range(min=1)
    )
    service_start_date = fields.Date(required=True)
    service_end_date = fields.Date(required=False, allow_none=True)
    assigned_staff_id = fields.UUID(required=False, allow_none=True)
    morning_enabled = fields.Boolean(load_default=True)
    evening_enabled = fields.Boolean(load_default=False)
    is_active = fields.Boolean(load_default=True)
    whatsapp_opt_in = fields.Boolean(load_default=True)
    opening_balance = fields.Decimal(
        load_default="0.00", as_string=True, places=2
    )
    notes = fields.String(required=False, allow_none=True, validate=validate.Length(max=1000))

    @validates("regular_milk_quantity_litres")
    def validate_regular_qty(self, value: Decimal):
        _validate_positive_regular_qty(value)

    @validates_schema
    def validate_dates_and_sessions(self, data, **kwargs):
        start = data.get("service_start_date")
        end = data.get("service_end_date")
        if start and end and end < start:
            raise ValidationError(
                {"service_end_date": ["Service end date cannot be earlier than start date."]}
            )
        if not data.get("morning_enabled") and not data.get("evening_enabled"):
            raise ValidationError(
                {"morning_enabled": ["At least one session (morning or evening) must be enabled."]}
            )


class CustomerUpdateSchema(Schema):
    full_name = fields.String(validate=validate.Length(min=2, max=120))
    whatsapp_number = fields.String(
        validate=validate.Regexp(STRICT_TEN_DIGIT_REGEX, error=STRICT_PHONE_ERROR)
    )
    email = fields.String(allow_none=True, validate=validate.Length(max=160))
    alternate_phone = fields.String(allow_none=True, validate=validate.Length(max=20))
    address = fields.String(validate=validate.Length(min=3, max=500))
    area = fields.String(allow_none=True, validate=validate.Length(max=120))
    milk_type_id = fields.UUID()
    regular_milk_quantity_litres = fields.Decimal(
        required=False,
        allow_none=False,
        places=3,
        error_messages={
            "null": "Regular daily milk quantity cannot be empty.",
            "invalid": "Regular daily milk quantity must be a valid positive number.",
        },
    )
    service_start_date = fields.Date()
    service_end_date = fields.Date(allow_none=True)
    morning_enabled = fields.Boolean()
    evening_enabled = fields.Boolean()
    is_active = fields.Boolean()
    whatsapp_opt_in = fields.Boolean()
    notes = fields.String(allow_none=True, validate=validate.Length(max=1000))

    @validates("regular_milk_quantity_litres")
    def validate_regular_qty(self, value: Decimal):
        _validate_positive_regular_qty(value)


class CustomerBulkRegularQtyItemSchema(Schema):
    customer_id = fields.UUID(
        required=True,
        error_messages={
            "required": "customer_id is required.",
            "null": "customer_id cannot be empty.",
            "invalid": "Invalid customer_id UUID.",
        },
    )
    regular_milk_quantity_litres = fields.Decimal(
        required=False,
        allow_none=False,
        places=3,
        error_messages={
            "null": "Regular daily milk quantity (Liters) cannot be empty.",
            "invalid": "Regular daily milk quantity must be a valid positive number.",
        },
    )
    regular_quantity = fields.Decimal(
        required=False,
        allow_none=False,
        places=3,
        error_messages={
            "null": "Regular daily milk quantity (Liters) cannot be empty.",
            "invalid": "Regular daily milk quantity must be a valid positive number.",
        },
    )

    @validates("regular_milk_quantity_litres")
    def validate_regular_qty(self, value: Decimal):
        _validate_positive_regular_qty(value)

    @validates("regular_quantity")
    def validate_regular_qty_alias(self, value: Decimal):
        _validate_positive_regular_qty(value)

    @validates_schema
    def normalize_quantity_field(self, data, **kwargs):
        primary = data.get("regular_milk_quantity_litres")
        alias = data.get("regular_quantity")
        if primary is None and alias is None:
            raise ValidationError(
                {
                    "regular_milk_quantity_litres": [
                        "Regular daily milk quantity (Liters) is required."
                    ]
                }
            )
        if primary is not None and alias is not None and primary != alias:
            raise ValidationError(
                {
                    "regular_milk_quantity_litres": [
                        "Conflicting quantity values provided in request."
                    ]
                }
            )
        if primary is None and alias is not None:
            data["regular_milk_quantity_litres"] = alias


class CustomerBulkRegularQtySchema(Schema):
    updates = fields.List(
        fields.Nested(CustomerBulkRegularQtyItemSchema),
        required=True,
        validate=validate.Length(min=1, max=500),
    )

    @validates_schema
    def validate_unique_customers(self, data, **kwargs):
        seen = set()
        for idx, row in enumerate(data.get("updates", [])):
            cid = row.get("customer_id")
            if cid in seen:
                raise ValidationError(
                    {"updates": [f"Duplicate customer_id at index {idx}."]}
                )
            seen.add(cid)


class MilkPriceUpdateSchema(Schema):
    price_per_litre = fields.Decimal(
        required=True, as_string=True, places=2, validate=validate.Range(min=1)
    )
    effective_from = fields.Date(required=True)
    reason = fields.String(required=False, allow_none=True, validate=validate.Length(max=255))


class CustomerDeleteSchema(Schema):
    reason = fields.String(
        required=False, allow_none=True, validate=validate.Length(max=500)
    )


class CustomerRestoreSchema(Schema):
    reactivate = fields.Boolean(load_default=True)

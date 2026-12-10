from marshmallow import Schema, fields, validate, validates_schema, ValidationError


class MilkTypeCreateSchema(Schema):
    code = fields.String(required=True, validate=validate.Length(min=2, max=32))
    name = fields.String(required=True, validate=validate.Length(min=2, max=80))
    default_price_per_litre = fields.Decimal(
        required=True, as_string=True, places=2, validate=validate.Range(min=1)
    )


class CustomerCreateSchema(Schema):
    full_name = fields.String(required=True, validate=validate.Length(min=2, max=120))
    whatsapp_number = fields.String(required=True, validate=validate.Length(min=10, max=20))
    email = fields.String(required=False, allow_none=True, validate=validate.Length(max=160))
    alternate_phone = fields.String(
        required=False, allow_none=True, validate=validate.Length(max=20)
    )
    address = fields.String(required=True, validate=validate.Length(min=3, max=500))
    area = fields.String(required=False, allow_none=True, validate=validate.Length(max=120))
    milk_type_id = fields.UUID(required=True)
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
    whatsapp_number = fields.String(validate=validate.Length(min=10, max=20))
    email = fields.String(allow_none=True, validate=validate.Length(max=160))
    alternate_phone = fields.String(allow_none=True, validate=validate.Length(max=20))
    address = fields.String(validate=validate.Length(min=3, max=500))
    area = fields.String(allow_none=True, validate=validate.Length(max=120))
    milk_type_id = fields.UUID()
    service_start_date = fields.Date()
    service_end_date = fields.Date(allow_none=True)
    morning_enabled = fields.Boolean()
    evening_enabled = fields.Boolean()
    is_active = fields.Boolean()
    whatsapp_opt_in = fields.Boolean()
    notes = fields.String(allow_none=True, validate=validate.Length(max=1000))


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

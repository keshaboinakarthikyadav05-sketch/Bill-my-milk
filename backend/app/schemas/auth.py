from marshmallow import Schema, ValidationError, fields, validate, validates_schema
from app.utils.validators import is_valid_email, validate_login_whatsapp_number


class LoginSchema(Schema):
    identifier_type = fields.String(
        required=False,
        allow_none=True,
        validate=validate.OneOf(["username", "email", "whatsapp"]),
    )
    identifier = fields.String(
        required=False, allow_none=True, validate=validate.Length(min=1, max=160)
    )
    username = fields.String(
        required=False, allow_none=True, validate=validate.Length(min=1, max=160)
    )
    password = fields.String(required=True, validate=validate.Length(min=1, max=128))
    portal = fields.String(
        required=False,
        allow_none=True,
        validate=validate.OneOf(["standard", "manager"]),
    )

    @validates_schema
    def validate_identifier_payload(self, data, **kwargs):
        raw_ident = (data.get("identifier") or data.get("username") or "").strip()
        ident_type = data.get("identifier_type")
        if not raw_ident:
            empty_msg = (
                "Please enter your WhatsApp number."
                if ident_type == "whatsapp"
                else "Please enter a valid email address."
                if ident_type == "email"
                else "Login identifier is required."
            )
            raise ValidationError({"identifier": [empty_msg]})

        if ident_type == "username" and "@" in raw_ident:
            raise ValidationError(
                {
                    "identifier": [
                        "Please enter your username, not an email address. Select Email Address to log in using your email."
                    ]
                }
            )
        if ident_type == "email" and not is_valid_email(raw_ident):
            raise ValidationError(
                {"identifier": ["Please enter a valid email address."]}
            )
        if ident_type == "whatsapp":
            _, _, err = validate_login_whatsapp_number(raw_ident)
            if err:
                raise ValidationError({"identifier": [err]})


class GoogleAuthSchema(Schema):
    credential = fields.String(required=True, validate=validate.Length(min=20, max=8192))
    portal = fields.String(
        required=False,
        allow_none=True,
        validate=validate.OneOf(["standard", "manager"]),
    )


class ChangePasswordSchema(Schema):
    current_password = fields.String(
        required=True, validate=validate.Length(min=1, max=128)
    )
    new_password = fields.String(
        required=True, validate=validate.Length(min=8, max=128)
    )


class AdminResetPasswordSchema(Schema):
    new_password = fields.String(
        required=False, allow_none=True, validate=validate.Length(min=8, max=128)
    )
    require_change_on_login = fields.Boolean(load_default=True)


class AdminSetupSchema(Schema):
    display_name = fields.String(required=True, validate=validate.Length(min=2, max=120))
    username = fields.String(required=True, validate=validate.Length(min=3, max=80))
    email = fields.Email(required=False, allow_none=True, load_default=None)
    password = fields.String(required=True, validate=validate.Length(min=8, max=128))
    setup_token = fields.String(required=True, validate=validate.Length(min=8, max=256))


class AdminCreateAccountSchema(Schema):
    display_name = fields.String(required=True, validate=validate.Length(min=2, max=120))
    username = fields.String(required=True, validate=validate.Length(min=3, max=80))
    email = fields.Email(required=False, allow_none=True, load_default=None)
    password = fields.String(required=True, validate=validate.Length(min=8, max=128))
    require_change_on_login = fields.Boolean(load_default=False)

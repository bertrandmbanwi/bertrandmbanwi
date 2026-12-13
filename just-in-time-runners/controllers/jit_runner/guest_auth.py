"""Authorization after Azure App Service authentication, never a JWT verifier.

Only use behind mandatory tenant/audience-restricted Easy Auth. Azure strips
caller-supplied principal headers. A generic WSGI/local HTTP host cannot provide
this trust boundary and must never expose this adapter to a network.
"""

import base64
import json


class GuestDenied(ValueError):
    pass


TENANT = 'http://schemas.microsoft.com/identity/claims/tenantid'
OBJECT = 'http://schemas.microsoft.com/identity/claims/objectidentifier'


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise GuestDenied('Ambiguous authenticated principal')
        result[key] = value
    return result


def authorize_guest(headers, identity, *, session, reservation, now):
    """Match platform-authenticated tenant/object ID to fresh trusted ARM data.

    The managed identity's object ID uniquely identifies the system-assigned
    identity. We do not accept a guest-supplied VM ID as evidence of ownership.
    """
    identity.validate(session, reservation, now=now)
    try:
        normalized = {}
        for name, value in headers.items():
            name = name.lower()
            if name in normalized:
                raise GuestDenied('Duplicate request header')
            normalized[name] = value
        encoded = normalized['x-ms-client-principal']
        if not isinstance(encoded, str) or not 0 < len(encoded) <= 16_384:
            raise GuestDenied('Missing authenticated principal')
        principal = json.loads(base64.b64decode(encoded, validate=True),
                               object_pairs_hook=_unique_object)
        if principal['auth_typ'] != 'aad':
            raise GuestDenied('Wrong identity provider')
        claims = principal['claims']
        if not isinstance(claims, list) or len(claims) > 100:
            raise GuestDenied('Invalid authenticated claims')
        selected = {}
        aliases = {'tid': TENANT, TENANT: TENANT, 'oid': OBJECT, OBJECT: OBJECT}
        for claim in claims:
            name, value = claim['typ'], claim['val']
            if not isinstance(name, str) or not isinstance(value, str):
                raise GuestDenied('Invalid authenticated claim')
            if name in aliases:
                canonical = aliases[name]
                if canonical in selected:
                    raise GuestDenied('Ambiguous authenticated identity')
                selected[canonical] = value
        if (selected[TENANT] != identity.tenant_id or
                selected[OBJECT] != identity.principal_id):
            raise GuestDenied('Caller is not the owned VM identity')
    except (KeyError, TypeError, ValueError, AttributeError, UnicodeError):
        raise GuestDenied('Guest identity was not authorized') from None

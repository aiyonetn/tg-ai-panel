"""Hesap yaşam döngüsü araçları: ekleme/kaldırma, durum, login/QR ve logout."""

from __future__ import annotations

from typing import Any, Dict, Mapping

from clients.tgapi_client import TGAPIClient

from ..hints import (
    ToolValidationError,
    get_bool,
    opt_str,
    require_str,
)


def tool_add_account(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    account_id = require_str(args, "id")
    if len(account_id) > 64:
        raise ToolValidationError("'id' en fazla 64 karakter olabilir")
    label = opt_str(args, "label", allow_empty=True)
    if label is not None and len(label) > 200:
        raise ToolValidationError("'label' en fazla 200 karakter olabilir")
    session = opt_str(args, "session")

    api_id_raw = args.get("api_id")
    api_id: Any = None
    if api_id_raw is not None:
        if isinstance(api_id_raw, bool) or not isinstance(api_id_raw, (int, str)):
            raise ToolValidationError("'api_id' metin veya tam sayı olmalı")
        if isinstance(api_id_raw, str):
            if not api_id_raw.strip():
                raise ToolValidationError("'api_id' boş olamaz")
            api_id = api_id_raw.strip()
        else:
            api_id = api_id_raw
    api_hash = opt_str(args, "api_hash")

    body: Dict[str, Any] = {"id": account_id}
    if label is not None:
        body["label"] = label
    if session is not None:
        body["session"] = session
    if api_id is not None:
        body["api_id"] = api_id
    if api_hash is not None:
        body["api_hash"] = api_hash
    return client.create_account(body)


def tool_remove_account(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    account = require_str(args, "account")
    delete_session = get_bool(args, "delete_session", default=False)
    return client.remove_account(account, delete_session=delete_session)


def tool_account_status(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    account = require_str(args, "account")
    return client.account_status(account)


def tool_login_send_code(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    account = require_str(args, "account")
    phone = opt_str(args, "phone")
    if phone is not None and len(phone) > 32:
        raise ToolValidationError("'phone' en fazla 32 karakter olabilir")
    return client.login_send_code(account, phone=phone)


def tool_login_verify(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    account = require_str(args, "account")
    code = require_str(args, "code")
    if len(code) > 32:
        raise ToolValidationError("'code' en fazla 32 karakter olabilir")
    password = opt_str(args, "password")
    return client.login_verify(account, code, password=password)


def tool_login_qr_start(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    account = require_str(args, "account")
    return client.login_qr_start(account)


def tool_login_qr_status(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    account = require_str(args, "account")
    login_id = require_str(args, "login_id")
    return client.login_qr_status(account, login_id)


def tool_logout(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    account = require_str(args, "account")
    return client.logout(account)

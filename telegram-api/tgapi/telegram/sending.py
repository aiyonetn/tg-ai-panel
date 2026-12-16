"""Mesaj gönderme, dosya yükleme/gönderme, iletme ve albüm gönderimleri."""
from __future__ import annotations

import asyncio
from typing import Any

from telethon import functions, types, utils

from ..domain.errors import ApiError, JobCanceled
from ..uploads import sender as upload_sender
from .mapping import build_reply_to


async def _extract_sent_message(client: Any, request: Any, result: Any, entity: Any) -> Any:
    """Ham TL gönderim yanıtından `Message` nesnesini çıkarır (Telethon high-level ile aynı)."""
    if isinstance(result, types.UpdateShortSentMessage):
        peer = await client._get_peer(entity)
        message = types.Message(
            id=result.id,
            peer_id=peer,
            message=getattr(request, "message", None) or "",
            date=result.date,
            out=result.out,
            media=getattr(result, "media", None),
            entities=getattr(result, "entities", None),
            reply_markup=getattr(request, "reply_markup", None),
            ttl_period=getattr(result, "ttl_period", None),
            reply_to=getattr(request, "reply_to", None),
        )
        message._finish_init(client, {}, entity)
        return message
    return client._get_response_message(request, result, entity)


async def _album_messages_from_result(
    client: Any,
    entity: Any,
    result: Any,
    multi_media: list[Any],
    reply_to: Any,
) -> list[Any]:
    """`SendMultiMediaRequest` yanıtından albüm mesajlarını öğe sırasıyla çıkarır (§19).

    - `Updates`/`UpdatesCombined`: Telethon'un `_get_response_message` eşlemesi
      `InputSingleMedia.random_id` sırasına göre yapılır; eksik/None varsa son N mesaja düşer.
    - `UpdateShortSentMessage` (tek öğe): id'den sentetik `Message` kurulur.
    - Hiçbiri olmazsa hedef sohbetin son `len(multi_media)` mesajı (id artan) kullanılır.
    """
    expected = len(multi_media)
    extracted: list[Any] | None = None
    if isinstance(result, (types.Updates, types.UpdatesCombined)):
        random_ids = [m.random_id for m in multi_media]
        try:
            mapped = client._get_response_message(random_ids, result, entity)
        except Exception:  # noqa: BLE001 - eşleme başarısızsa aşağıdaki yedeğe düş
            mapped = None
        if isinstance(mapped, list) and len(mapped) == expected and all(m is not None for m in mapped):
            extracted = list(mapped)
    if extracted is None:
        if isinstance(result, types.UpdateShortSentMessage) and expected == 1:
            try:
                peer = await client._get_peer(entity)
                message = types.Message(
                    id=result.id,
                    peer_id=peer,
                    message="",
                    date=result.date,
                    out=result.out,
                    media=getattr(result, "media", None),
                    entities=getattr(result, "entities", None),
                    reply_to=reply_to,
                )
                message._finish_init(client, {}, entity)
                return [message]
            except Exception:  # noqa: BLE001 - sentetik mesaj kurulamazsa yedeğe düş
                pass
        try:
            recent = await client.get_messages(entity, limit=expected)
        except Exception:  # noqa: BLE001
            return []
        try:
            recent_list = list(recent) if recent is not None else []
        except TypeError:
            return []
        if len(recent_list) < expected:
            return []
        extracted = sorted(recent_list[:expected], key=lambda m: int(getattr(m, "id", 0) or 0))
    return extracted


async def _send_uploaded_reply(
    client: Any,
    entity: Any,
    input_file: Any,
    *,
    caption: str,
    parse_mode: str | None,
    topic: int | None,
    reply_to_message_id: int,
    attributes: list[Any] | None,
    thumb: Any | None,
    supports_streaming: bool,
    force_document: bool,
    silent: bool,
) -> Any:
    """Yüklenmiş dosyayı `InputReplyToMessage` ile gönderir (topic ile `top_msg_id`).

    Telethon `send_file(reply_to=...)` yalnız int/Message kabul edip `top_msg_id`
    kuramadığından ham `SendMediaRequest` kullanılır; medya dönüşümü Telethon'un
    `_file_to_media` yardımcısıyla yapılır.
    """
    peer = await client.get_input_entity(entity)
    parsed_caption, entities = await client._parse_message_text(caption or "", parse_mode)
    _handle, media, _image = await client._file_to_media(
        input_file,
        force_document=bool(force_document),
        attributes=list(attributes or []),
        thumb=thumb,
        supports_streaming=bool(supports_streaming),
    )
    if not media:
        raise ValueError("Yüklenen dosya medyaya dönüştürülemedi")
    reply = types.InputReplyToMessage(
        reply_to_msg_id=int(reply_to_message_id),
        top_msg_id=int(topic) if topic is not None else None,
    )
    request = functions.messages.SendMediaRequest(
        peer=peer,
        media=media,
        message=parsed_caption or "",
        entities=entities,
        reply_to=reply,
        silent=True if silent else None,
        clear_draft=False,
    )
    result = await client(request)
    return await _extract_sent_message(client, request, result, entity)


class SendingMixin:
    """`TelegramManager` için gönderme işlemleri."""

    async def send_text(
        self,
        account: str,
        entity: Any,
        *,
        text: str,
        topic: int | None = None,
        reply_to_message_id: int | None = None,
        parse_mode: str | None = None,
        silent: bool = False,
        cancel_event: asyncio.Event | None = None,
    ) -> Any:
        """Metin mesajı gönderir (`send_message`); `Message` döner.

        `reply_to_message_id` verilirse `InputReplyToMessage` (topic ile `top_msg_id`) kullanılır.
        """
        client = await self.get_client(account)
        kwargs: dict[str, Any] = {}
        reply_to = build_reply_to(topic, reply_to_message_id)
        if reply_to is not None:
            kwargs["reply_to"] = reply_to
        if parse_mode:
            kwargs["parse_mode"] = parse_mode
        if silent:
            kwargs["silent"] = True

        async def _do() -> Any:
            if cancel_event is not None and cancel_event.is_set():
                raise JobCanceled()
            if reply_to_message_id is not None:
                peer = await client.get_input_entity(entity)
                parsed_text, entities = await client._parse_message_text(text, parse_mode)
                reply = types.InputReplyToMessage(
                    reply_to_msg_id=int(reply_to_message_id),
                    top_msg_id=int(topic) if topic is not None else None,
                )
                request = functions.messages.SendMessageRequest(
                    peer=peer,
                    message=parsed_text,
                    entities=entities,
                    no_webpage=False,
                    reply_to=reply,
                    silent=True if silent else None,
                    clear_draft=False,
                )
                result = await client(request)
                return await _extract_sent_message(client, request, result, entity)
            return await client.send_message(entity, text, **kwargs)

        return await self._run_telegram(_do, operation="mesaj gönderme", cancel_event=cancel_event)

    async def forward_messages(
        self,
        account: str,
        entity: Any,
        message_id: int,
        *,
        from_peer: Any,
        topic: int | None = None,
        hide_author: bool = False,
        drop_media_captions: bool = False,
        cancel_event: asyncio.Event | None = None,
    ) -> Any:
        """Tek mesajı Telegram forward'ı olarak iletir (`Message` döner).

        `drop_author=hide_author`; `drop_media_captions` yalnızca `hide_author=True`
        ile geçirilir. `topic` verilirse `top_msg_id` olarak gider.
        `ChatForwardsRestrictedError` → 403 `FORWARD_NOT_ALLOWED` (retryable=False);
        diğer RPC hataları → 502 `FORWARD_FAILED` (retryable=True); flood →
        `_run_telegram` politikası (`FLOOD_WAIT` 429).
        """
        client = await self.get_client(account)

        async def _do() -> Any:
            if cancel_event is not None and cancel_event.is_set():
                raise JobCanceled()
            kwargs: dict[str, Any] = {
                "from_peer": from_peer,
                "drop_author": bool(hide_author),
            }
            if topic is not None:
                kwargs["top_msg_id"] = int(topic)
            if drop_media_captions:
                kwargs["drop_media_captions"] = True
            result = await client.forward_messages(entity, int(message_id), **kwargs)
            if isinstance(result, (list, tuple)):
                return result[0] if result else None
            return result

        message = await self._run_telegram(
            _do,
            operation="iletme",
            cancel_event=cancel_event,
            error_code="FORWARD_FAILED",
        )
        if message is None:
            raise ApiError(
                "FORWARD_FAILED",
                f"Telegram iletme sonucu mesaj döndürmedi: message_id={int(message_id)}",
                502,
                retryable=True,
                details={"operation": "iletme", "message_id": int(message_id)},
            )
        return message

    async def send_upload(
        self,
        account: str,
        entity: Any,
        input_file: Any,
        *,
        caption: str = "",
        parse_mode: str | None = None,
        topic: int | None = None,
        reply_to_message_id: int | None = None,
        attributes: list[Any] | None = None,
        thumb: Any | None = None,
        supports_streaming: bool = True,
        force_document: bool = False,
        silent: bool = False,
        cancel_event: asyncio.Event | None = None,
    ) -> Any:
        """Yüklenmiş `InputFile`/`InputFileBig`'i `send_file` ile gönderir (`Message` döner)."""
        client = await self.get_client(account)
        reply_to = build_reply_to(topic, reply_to_message_id)

        async def _do() -> Any:
            if cancel_event is not None and cancel_event.is_set():
                raise JobCanceled()
            if reply_to_message_id is not None:
                return await _send_uploaded_reply(
                    client,
                    entity,
                    input_file,
                    caption=caption,
                    parse_mode=parse_mode,
                    topic=int(topic) if topic is not None else None,
                    reply_to_message_id=int(reply_to_message_id),
                    attributes=attributes,
                    thumb=thumb,
                    supports_streaming=bool(supports_streaming),
                    force_document=bool(force_document),
                    silent=bool(silent),
                )
            return await upload_sender.send_uploaded(
                client,
                entity,
                input_file,
                caption=caption,
                parse_mode=parse_mode,
                reply_to=reply_to,
                attributes=attributes,
                thumb=thumb,
                supports_streaming=supports_streaming,
                force_document=force_document,
                silent=silent,
            )

        return await self._run_telegram(_do, operation="dosya gönderme", cancel_event=cancel_event)

    async def send_album(
        self,
        account: str,
        entity: Any,
        items: list[dict[str, Any]],
        *,
        topic: int | None = None,
        reply_to_message_id: int | None = None,
        silent: bool = False,
        cancel_event: asyncio.Event | None = None,
    ) -> list[Any]:
        """Yüklenmiş dosyaları medya grubu olarak gönderir (§19); mesajları öğe sırasıyla döner.

        Her öğe sözlüğü: `{input_file, caption, parse_mode, attributes, thumb,
        supports_streaming, force_document, media_class}`. Öğeler `media_class`
        (`video` | `document`) sınıfına göre ardışık koşulara ayrılır ve her koşu
        `messages.sendMultiMedia` ile gönderilir; sonuçta dönen mesajlar öğe sırasıyla
        birleştirilir. Canlı doğrulama: Telegram sunucusu `video` ile `document`
        medyasını **aynı** `sendMultiMedia` grubunda reddeder (`MEDIA_INVALID`);
        yalnız aynı sınıf öğeler (tümü video veya tümü belge; ör. `.srt` + `.srt`)
        tek grupta birleşir (TDLib `is_homogenous_media_group_content`: Document/Audio
        homojen içeriktir). Bu yüzden video + `.srt` pratiğinde ilk koşu video,
        ikinci koşu `.srt` mesajını ayrı grup (yalnız 1 öğe) olarak alır; gönderim
        tek `sending` adımında, tek job içinde ve öğe sırası korunarak yapılır.

        - Her koşu `sendMultiMedia` öncesi öğe başına `InputSingleMedia` kurar:
          caption `_parse_message_text` ile (parse_mode + entities), medya
          `_file_to_media` -> `InputMediaUploadedDocument` -> `messages.uploadMedia`
          -> `InputMediaDocument`. (`sendMultiMedia` ham `inputMediaUploaded*`
          kabul etmez: `MediaInvalidError`; Telethon `_send_album` ile aynı yol.)
        - `random_id` öğe başına `InputSingleMedia` tarafından otomatik üretilir.
        - `reply_to` `build_reply_to` sonucudur (`InputReplyToMessage`); birden fazla
          koşuda yalnız ilk koşu `reply_to_message_id`'yi taşır, sonraki koşular
          yalnız `topic` (`top_msg_id`/`reply_to_msg_id`) ile forum konusuna gider.
        - `silent=True` her koşu `SendMultiMediaRequest.silent=True` ile gönderilir.
        - Koşu yanıtından mesajlar çıkarılamazsa `UPLOAD_FAILED` (502, retryable).
        """
        if not items:
            raise ApiError("VALIDATION_ERROR", "Albüm öğeleri boş olamaz.", 422, details={"field": "items"})
        client = await self.get_client(account)

        def _tl_reply_to(include_reply_to: bool) -> Any:
            if include_reply_to:
                raw = build_reply_to(topic, reply_to_message_id)
            else:
                # Sonraki koşular: yalnız topic varsa forum konusuna bağla.
                raw = build_reply_to(topic, None)
            if raw is None:
                return None
            if isinstance(raw, int):
                # `SendMultiMediaRequest.reply_to` int kabul etmez → InputReplyToMessage.
                return types.InputReplyToMessage(reply_to_msg_id=int(raw))
            return raw

        def _media_class(spec: dict[str, Any]) -> str:
            raw_class = spec.get("media_class")
            if raw_class in ("video", "document"):
                return str(raw_class)
            return "document" if bool(spec.get("force_document", False)) else "video"

        runs: list[list[dict[str, Any]]] = []
        for spec in items:
            if runs and _media_class(runs[-1][0]) == _media_class(spec):
                runs[-1].append(spec)
            else:
                runs.append([spec])

        all_messages: list[Any] = []
        for run_index, run in enumerate(runs):
            run_reply_to = _tl_reply_to(run_index == 0)

            async def _do(
                run: list[dict[str, Any]] = run, run_reply_to: Any = run_reply_to
            ) -> list[Any]:
                if cancel_event is not None and cancel_event.is_set():
                    raise JobCanceled()
                peer = await client.get_input_entity(entity)
                multi_media: list[Any] = []
                for spec in run:
                    caption = str(spec.get("caption") or "")
                    try:
                        parsed_caption, entities = await client._parse_message_text(
                            caption, spec.get("parse_mode")
                        )
                    except ValueError as exc:
                        raise ApiError(
                            "VALIDATION_ERROR",
                            f"Albüm öğesi caption'ı parse_mode ile çözümlenemedi: {exc}",
                            422,
                            retryable=False,
                            details={"operation": "albüm gönderme", "parse_mode": spec.get("parse_mode")},
                        ) from exc
                    _handle, media, _image = await client._file_to_media(
                        spec["input_file"],
                        force_document=bool(spec.get("force_document", False)),
                        attributes=list(spec.get("attributes") or []),
                        thumb=spec.get("thumb"),
                        supports_streaming=bool(spec.get("supports_streaming", True)),
                        # Telethon `_send_album` gibi: sesi olmayan kısa videoların GIF
                        # (`DocumentAttributeAnimated`) olarak sınıflandırılmasını engeller;
                        # animasyonlu belge medya grubunda `MediaEmptyError` ürettiği için zorunlu.
                        nosound_video=True,
                    )
                    if not media:
                        raise ApiError(
                            "UPLOAD_FAILED",
                            "Yüklenen dosya albüm medyasına dönüştürülemedi.",
                            502,
                            retryable=True,
                            details={"operation": "albüm gönderme"},
                        )
                    # `messages.sendMultiMedia` ham `inputMediaUploaded*` kabul etmez
                    # (`MediaInvalidError`); Telethon'un `_send_album`'u gibi önce
                    # `uploadMedia` ile belgeye çevrilir (InputFile/InputFileBig zaten yüklü).
                    if isinstance(
                        media,
                        (types.InputMediaUploadedDocument, types.InputMediaDocumentExternal),
                    ):
                        uploaded = await client(functions.messages.UploadMediaRequest(peer, media=media))
                        media = utils.get_input_media(
                            uploaded.document,
                            supports_streaming=bool(spec.get("supports_streaming", True)),
                        )
                    elif isinstance(media, (types.InputMediaUploadedPhoto, types.InputMediaPhotoExternal)):
                        uploaded = await client(functions.messages.UploadMediaRequest(peer, media=media))
                        media = utils.get_input_media(uploaded.photo)
                    multi_media.append(
                        types.InputSingleMedia(media, message=parsed_caption or "", entities=entities)
                    )
                request = functions.messages.SendMultiMediaRequest(
                    peer=peer,
                    multi_media=multi_media,
                    reply_to=run_reply_to,
                    silent=True if silent else None,
                    clear_draft=False,
                )
                result = await client(request)
                messages = await _album_messages_from_result(client, entity, result, multi_media, run_reply_to)
                if len(messages) != len(run):
                    raise ApiError(
                        "UPLOAD_FAILED",
                        f"Albüm gönderimi yanıtından {len(run)} öğenin {len(messages)} mesajı çıkarılabildi.",
                        502,
                        retryable=True,
                        details={"operation": "albüm gönderme", "expected": len(run), "got": len(messages)},
                    )
                return messages

            all_messages.extend(
                await self._run_telegram(_do, operation="albüm gönderme", cancel_event=cancel_event)
            )
        return all_messages

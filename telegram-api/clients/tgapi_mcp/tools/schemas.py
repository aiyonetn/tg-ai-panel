"""Araç girdi şemaları (JSON Schema) — 14 MCP aracı."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from ..hints import MAX_LIMIT, MAX_WAIT_SECONDS


def _schema(properties: Dict[str, Any], required: Optional[List[str]] = None) -> Dict[str, Any]:
    schema: Dict[str, Any] = {
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }
    if required:
        schema["required"] = list(required)
    return schema


_ACCOUNT_PROP = {
    "type": "string",
    "description": "Hesap ID'si (örn. 'test'). Verilmezse sunucunun varsayılan hesabı kullanılır.",
}
_WAIT_SECONDS_PROP = {
    "type": "number",
    "minimum": 0,
    "maximum": MAX_WAIT_SECONDS,
    "description": (
        "0'dan büyükse iş terminal (done/failed/canceled) olana kadar en fazla "
        "bu kadar saniye beklenir ve sonuç {'job': ..., 'timed_out': bool} olur; "
        "0 veya yoksa yalnızca job oluşturulur ve hemen döner."
    ),
}

TOOLS: List[Dict[str, Any]] = [
    {
        "name": "tg_health",
        "description": (
            "TG AI Panel sağlık durumunu döndürür (anahtarsız): durum, sürüm, "
            "AES arka ucu (cryptg), varsayılan hesap, hesaplar, job sayaçları. "
            "İlk çağrı olarak sunucunun ayakta olduğunu doğrulamak için kullanın."
        ),
        "inputSchema": _schema({}),
    },
    {
        "name": "tg_list_accounts",
        "description": (
            "Tanımlı Telegram hesaplarını listeler (id, etiket, varsayılan, session "
            "yolu). İsteğe bağlı `account` verilirse o hesabın profilini (user_id, "
            "premium, DC, max_parts, max_file_bytes) döndürür; bu çağrı Telegram'a "
            "bağlanır. Testlerde yalnızca 'test' hesabını kullanın."
        ),
        "inputSchema": _schema(
            {
                "account": {
                    "type": "string",
                    "description": "Hesap ID'si (örn. 'test'); verilirse profil döner, verilmezse liste.",
                }
            }
        ),
    },
    {
        "name": "tg_upload_file",
        "description": (
            "Yerel bir dosyayı Telegram'a yükler (POST /v1/uploads) ve async job "
            "oluşturur. `dry_run=true` mesaj GÖNDERMEZ, yalnızca yükleme hızını "
            "ölçer (target gerekmez). Gerçek gönderimde `target` zorunludur; "
            "testlerde yalnızca 'me' (Kaydedilenler) hedefini kullanın. "
            "`wait_seconds` verilirse iş terminal olana kadar beklenir ve "
            "{job, timed_out} döner; verilmezse oluşturulan job döner (sonra "
            "tg_get_job/tg_wait_job kullanın). Boyut sınırı: non-premium 2 GiB, "
            "premium 4 GiB. v0.1'de silme yoktur. 'as' varsayılanı auto: video "
            "uzantısı + ffprobe başarılıysa video, değilse doküman. "
            "`precheck=true` ise göndermeden önce mükerrer kontrol yapılır; "
            "eşleşme varsa API 409 DUPLICATE_UPLOAD döner, job oluşmaz ve bu "
            "araç isError=true + details.matches ile döner. "
            "`reply_to_message_id` verilirse dosya o mesaja yanıt olarak gönderilir."
        ),
        "inputSchema": _schema(
            {
                "file_path": {
                    "type": "string",
                    "description": (
                        "Yüklenecek yerel dosyanın yolu. MUTLAK yol önerilir "
                        "(örn. /tmp/test.bin veya /home/kullanici/dosya.mkv); "
                        "göreli yollar MCP sürecinin çalışma dizinine göre "
                        "mutlaklaştırılır. Dosya izinli kökler altında olmalıdır."
                    ),
                },
                "target": {
                    "type": "string",
                    "description": (
                        "Hedef sohbet: 'me' (Kaydedilenler), sayısal sohbet ID'si "
                        "veya @kullanıcıadı. dry_run=false ise zorunludur."
                    ),
                },
                "topic": {
                    "type": "integer",
                    "description": "Forum konu ID'si (opsiyonel; target ile birlikte kullanılır).",
                },
                "caption": {
                    "type": "string",
                    "description": "Mesaj başlığı (opsiyonel; varsayılan boş).",
                },
                "account": _ACCOUNT_PROP,
                "as": {
                    "type": "string",
                    "enum": ["auto", "video", "document"],
                    "description": "Gönderim türü: auto (varsayılan), video veya document.",
                },
                "concurrency": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 32,
                    "description": "Paralel parça sayısı (1..32; varsayılan 8, en iyi 8–16).",
                },
                "part_size_kb": {
                    "type": "integer",
                    "enum": [128, 256, 512],
                    "description": "Parça boyutu KiB (128, 256 veya 512; varsayılan 512).",
                },
                "thumbnail": {
                    "type": "string",
                    "description": "Kapak: 'auto' (varsayılan), 'none' veya izinli kök altında JPG yolu.",
                },
                "parse_mode": {
                    "type": "string",
                    "enum": ["html", "md"],
                    "description": "Caption ayrıştırma modu (html, md veya verilmez).",
                },
                "supports_streaming": {
                    "type": "boolean",
                    "description": "Video streaming desteği (varsayılan true).",
                },
                "dry_run": {
                    "type": "boolean",
                    "description": "true ise yükleme yapılır ama mesaj gönderilmez; hız ölçmek için kullanın.",
                },
                "idempotency_key": {
                    "type": "string",
                    "description": (
                        "1..128 karakterlik anahtar. Aynı anahtar + aynı istek aynı "
                        "job'ı döndürür; farklı gövde 409 IDEMPOTENCY_CONFLICT verir."
                    ),
                },
                "precheck": {
                    "type": "boolean",
                    "description": (
                        "true ise göndermeden önce mükerrer kontrol (caption/size/"
                        "name/hash) yapılır; eşleşme varsa 409 DUPLICATE_UPLOAD "
                        "(job oluşmaz) ve isError=true döner. dry_run=true iken yok "
                        "sayılır. Varsayılan false."
                    ),
                },
                "reply_to_message_id": {
                    "type": "integer",
                    "minimum": 1,
                    "description": (
                        "Dosyanın yanıt olarak gönderileceği mesaj ID'si (opsiyonel; "
                        "target zorunlu). Örn. tg_search/tg_get_messages ile bulunan "
                        "bir mesajın `id` değeri."
                    ),
                },
                "wait_seconds": _WAIT_SECONDS_PROP,
            },
            required=["file_path"],
        ),
    },
    {
        "name": "tg_send_message",
        "description": (
            "Belirtilen sohbete metin mesajı gönderir (POST /v1/messages) ve async "
            "job oluşturur. Testlerde yalnızca target='me' kullanın; başka "
            "sohbete/kanala izinsiz mesaj göndermeyin. `wait_seconds` verilirse "
            "iş terminal olana kadar beklenir ve {job, timed_out} döner; yoksa "
            "oluşturulan job döner. `reply_to_message_id` verilirse mesaj o "
            "mesaja yanıt olarak gönderilir (result.reply_to / "
            "result.reply_to_message_id)."
        ),
        "inputSchema": _schema(
            {
                "target": {
                    "type": "string",
                    "description": "Hedef: 'me' (Kaydedilenler), sayısal sohbet ID'si veya @kullanıcıadı.",
                },
                "text": {"type": "string", "description": "Mesaj metni (boş olamaz)."},
                "topic": {
                    "type": "integer",
                    "description": "Forum konu ID'si (opsiyonel; target ile birlikte).",
                },
                "account": _ACCOUNT_PROP,
                "parse_mode": {
                    "type": "string",
                    "enum": ["html", "md"],
                    "description": "Metin ayrıştırma modu (html, md veya verilmez).",
                },
                "silent": {
                    "type": "boolean",
                    "description": "true ise sessiz gönderim (bildirim üretmez).",
                },
                "idempotency_key": {
                    "type": "string",
                    "description": "1..128 karakterlik idempotency anahtarı.",
                },
                "reply_to_message_id": {
                    "type": "integer",
                    "minimum": 1,
                    "description": (
                        "Yanıtlanacak mesaj ID'si (opsiyonel; forum'da topic ile "
                        "birlikte reply_to_msg_id/top_msg_id olarak kurulur). Örn. "
                        "tg_search veya tg_get_messages çıktısındaki mesaj `id`."
                    ),
                },
                "wait_seconds": _WAIT_SECONDS_PROP,
            },
            required=["target", "text"],
        ),
    },
    {
        "name": "tg_get_job",
        "description": (
            "Bir job'ın güncel durumunu döndürür (GET /v1/jobs/{job_id}): status "
            "(queued/running/uploading/sending/done/failed/canceled), progress, "
            "result, error. İşin kendi hatası burada `error` alanındadır; çağrı "
            "başarılıysa isError=false döner."
        ),
        "inputSchema": _schema(
            {
                "job_id": {
                    "type": "string",
                    "description": "Job ID'si (örn. job_1a2b3c4d5e6f).",
                }
            },
            required=["job_id"],
        ),
    },
    {
        "name": "tg_wait_job",
        "description": (
            "Bir job terminal (done/failed/canceled) olana kadar bekler; sonuç "
            "{job, timed_out} olur (GET /v1/jobs/{job_id}/wait). `timeout_seconds` "
            "toplam bekleme bütçesidir (varsayılan 60; 0 = anında durum döner; en "
            "fazla 3600). Süre dolarsa timed_out=true ve job'ın son durumu döner; "
            "bu bir API hatası değildir (isError=false)."
        ),
        "inputSchema": _schema(
            {
                "job_id": {"type": "string", "description": "Job ID'si."},
                "timeout_seconds": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": MAX_WAIT_SECONDS,
                    "description": "Toplam bekleme süresi (sn); varsayılan 60, 0 = beklemeden durum.",
                },
            },
            required=["job_id"],
        ),
    },
    {
        "name": "tg_list_chats",
        "description": (
            "Hesabın sohbet/diyalog listesini döndürür (GET /v1/chats): id, title, "
            "type, username, unread, last_message_date. `query` ile başlık/kullanıcı "
            "adı aranabilir. Bir hedefi göndermeden önce doğrulamak için kullanın; "
            "testlerde hedef 'me' olmalıdır."
        ),
        "inputSchema": _schema(
            {
                "account": _ACCOUNT_PROP,
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": MAX_LIMIT,
                    "description": "Liste boyutu (1..100; varsayılan 30).",
                },
                "query": {
                    "type": "string",
                    "description": "Başlık/kullanıcı adı araması (opsiyonel).",
                },
            }
        ),
    },
    {
        "name": "tg_list_topics",
        "description": (
            "Bir forum grubunun konularını salt okunur listeler "
            "(GET /v1/chats/{chat}/topics): id, title, top_message, "
            "unread_count, closed, pinned, hidden, date, icon_color; data = "
            "{chat:{id,title,type,is_forum}, items, count}. `q` ile konu "
            "başlığında arama yapılır; `limit` 1..100 (varsayılan 50). Sohbet "
            "forum grubu değilse isError=true + NOT_A_FORUM döner; konu "
            "listesi üyeliğe/izne bağlıdır. Items General (id=1) dahil "
            "olabilir; count toplam sayıdır. Bir konunun mesajlarını okumak "
            "için `id` değerini tg_get_messages(topic=ID) ile kullanın. Mesaj "
            "göndermez/silmez."
        ),
        "inputSchema": _schema(
            {
                "chat": {
                    "type": "string",
                    "description": (
                        "Forum grubu: sayısal ID (örn. -1003930719892), "
                        "@kullanıcıadı veya 'me' (me forum değildir)."
                    ),
                },
                "account": _ACCOUNT_PROP,
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": MAX_LIMIT,
                    "description": "Konu sayısı (1..100; varsayılan 50).",
                },
                "q": {
                    "type": "string",
                    "description": "Konu başlığı arama metni (opsiyonel; boşsa yok sayılır).",
                },
            },
            required=["chat"],
        ),
    },
    {
        "name": "tg_get_messages",
        "description": (
            "Bir sohbetin son mesajlarını salt okunur listeler (GET /v1/messages): "
            "id, date, sender_id, text, reply_to, media. Gönderim sonrası doğrulama "
            "veya sohbet içeriğini okumak için kullanın. `topic` verilirse sohbet "
            "forum grubu olmalıdır (değilse isError=true + NOT_A_FORUM) ve yalnızca "
            "o forum konusunun mesajları döner (konu ID'sini tg_list_topics ile "
            "bulun; mesajlardaki `reply_to` konuyu gösterir). v0.1'de silme/"
            "değiştirme yoktur."
        ),
        "inputSchema": _schema(
            {
                "chat": {
                    "type": "string",
                    "description": "Sohbet: 'me' (Kaydedilenler), sayısal ID veya @kullanıcıadı.",
                },
                "account": _ACCOUNT_PROP,
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": MAX_LIMIT,
                    "description": "Mesaj sayısı (1..100; varsayılan 20).",
                },
                "offset_id": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Bu mesaj ID'sinden daha eski mesajları getir (sayfalama).",
                },
                "topic": {
                    "type": "integer",
                    "minimum": 1,
                    "description": (
                        "Forum konu ID'si (opsiyonel; sohbet forum grubu olmalı; "
                        "yalnız o konunun mesajları döner)."
                    ),
                },
            },
            required=["chat"],
        ),
    },
    {
        "name": "tg_search",
        "description": (
            "Tüm sohbetlerde, belirli bir sohbette veya forum konusunda mesaj arar "
            "(GET /v1/search; salt okunur; mesaj göndermez/silmez). `q` zorunlu "
            "(1..200 karakter). `chat` yoksa global arama (scope.global=true, her "
            "öğede sohbet bilgisi çözülür); `chat` verilirse o sohbette; "
            "`chat`+`topic` forum grubunda o konuda arar (sohbet forum değilse "
            "isError=true + NOT_A_FORUM). `topic` yalnızca `chat` ile kullanılabilir. "
            "Sonuç: {query, scope:{global,chat,topic}, items:[{chat:{id,title,"
            "type,username,is_forum?}, message:{id,date,sender_id,text,reply_to,"
            "media}}], count}. Bulunan mesajın `message.id` değerini "
            "tg_send_message/tg_upload_file `reply_to_message_id` alanında "
            "kullanabilirsiniz."
        ),
        "inputSchema": _schema(
            {
                "q": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 200,
                    "description": "Arama metni (zorunlu; boş olamaz, 1..200 karakter).",
                },
                "chat": {
                    "type": "string",
                    "description": (
                        "Sohbet: 'me', sayısal ID veya @kullanıcıadı (opsiyonel; "
                        "verilmezse tüm sohbetlerde arar)."
                    ),
                },
                "topic": {
                    "type": "integer",
                    "minimum": 1,
                    "description": (
                        "Forum konu ID'si (opsiyonel; yalnızca chat ile; sohbet "
                        "forum grubu olmalı, değilse NOT_A_FORUM)."
                    ),
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": MAX_LIMIT,
                    "description": "Sonuç sayısı (1..100; varsayılan 20).",
                },
                "offset_id": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Bu mesaj ID'sinden daha eski sonuçlar (chat aramasında; opsiyonel).",
                },
                "account": _ACCOUNT_PROP,
            },
            required=["q"],
        ),
    },
    {
        "name": "tg_precheck_upload",
        "description": (
            "Yükleme öncesi mükerrer kontrolü yapar (POST /v1/uploads/precheck; "
            "salt okunur, job oluşturmaz, mesaj göndermez). Hedefte (topic varsa o "
            "konuda) son `scan_limit` mesajı caption/size/name için tarar ve yerel "
            "upload hash defterine bakar; `exists:true` ise `matches` nedenleriyle "
            "(caption/size/name/hash) döner. `file_path` ve `target` zorunlu; "
            "`topic` yalnızca forum grubunda (değilse NOT_A_FORUM); `file_path` "
            "yoksa FILE_NOT_FOUND. Sonuç: {exists, matches:[{source, message_id, "
            "job_id, date, caption, reasons, document:{id,name,size,mime,"
            "duration,width,height}}], scanned:{telegram_messages,local_uploads}, "
            "target, topic, file:{path,name,size,sha256}, query}. Eşleşme varsa "
            "tg_upload_file(precheck=true) 409 DUPLICATE_UPLOAD verir (job yok)."
        ),
        "inputSchema": _schema(
            {
                "file_path": {
                    "type": "string",
                    "description": (
                        "Yüklenecek yerel dosyanın yolu (mutlak önerilir; izinli kök "
                        "altında olmalı; dosya yoksa FILE_NOT_FOUND)."
                    ),
                },
                "target": {
                    "type": "string",
                    "description": "Hedef sohbet (zorunlu): 'me', sayısal ID veya @kullanıcıadı.",
                },
                "topic": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Forum konu ID'si (opsiyonel; hedef forum grubu olmalı).",
                },
                "caption": {
                    "type": "string",
                    "description": "Karşılaştırılacak caption (opsiyonel; boş olabilir).",
                },
                "hash": {
                    "type": "string",
                    "description": (
                        "Karşılaştırılacak SHA-256 hex (64 hex; opsiyonel; file_path "
                        "ile birlikteyse dosyanın hesaplanan hash'i esas alınır)."
                    ),
                },
                "scan_limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 200,
                    "description": "Hedefte taranacak son mesaj sayısı (1..200; varsayılan 100).",
                },
                "account": _ACCOUNT_PROP,
            },
            required=["file_path", "target"],
        ),
    },
    {
        "name": "tg_download",
        "description": (
            "Bir Telegram mesajındaki medya/dosyayı sunucudaki `dest_dir` dizinine "
            "indirir (POST /v1/downloads; job kind=download; async; mesaj "
            "göndermez/silmez). Kaynak: `message_link` (t.me/c/<internal_id>/"
            "<msg_id>, t.me/c/<internal_id>/<topic_id>/<msg_id>, t.me/<kullanıcı"
            "adı>/<msg_id>, t.me/<kullanıcıadı>/<topic_id>/<msg_id>; http/https "
            "veya şemasız) VEYA `chat`+`message_id`; ikisi birlikte verilemez. "
            "`dest_dir` zorunlu (mutlak, izinli kök altında; yoksa oluşturulur; "
            "hedef dosya varsa otomatik sonek alır, mevcut dosya ezilmez). "
            "Mesajda medya yoksa job failed `NO_MEDIA` (isError=false + "
            "job.status=failed); geçersiz link 400 `LINK_INVALID`; indirme hatası "
            "502 `DOWNLOAD_FAILED` (retryable). `wait_seconds>0` ise terminal "
            "olana kadar bekler ve {job, timed_out} döner; job failed olsa bile "
            "bu bir API hatası değildir (isError=false; job.status/error bakın). "
            "Sonuç result: {source, path, file_name, size, bytes, sha256, "
            "media_type, duration, width, height, dest_dir, verification}."
        ),
        "inputSchema": _schema(
            {
                "dest_dir": {
                    "type": "string",
                    "description": (
                        "Hedef dizin (zorunlu; mutlak önerilir; izinli kök altında; "
                        "yoksa oluşturulur; dosya ise DEST_INVALID)."
                    ),
                },
                "message_link": {
                    "type": "string",
                    "description": (
                        "Telegram mesaj linki (t.me/c/... veya t.me/<kullanıcıadı>/...; "
                        "http/https veya şemasız). chat+message_id ile birlikte verilemez."
                    ),
                },
                "chat": {
                    "type": "string",
                    "description": "Kaynak sohbet: 'me', sayısal ID veya @kullanıcıadı (message_id ile birlikte).",
                },
                "message_id": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Kaynak mesaj ID'si (chat ile birlikte).",
                },
                "filename": {
                    "type": "string",
                    "description": (
                        "Kaydedilecek güvenli tek dosya adı (opsiyonel; yol ayırıcı/"
                        "`..` yok; yoksa belge adı veya telegram_<chat>_<msg>.<uzantı>)."
                    ),
                },
                "account": _ACCOUNT_PROP,
                "idempotency_key": {
                    "type": "string",
                    "description": "1..128 karakterlik idempotency anahtarı (opsiyonel).",
                },
                "wait_seconds": _WAIT_SECONDS_PROP,
            },
            required=["dest_dir"],
        ),
    },
    {
        "name": "tg_forward",
        "description": (
            "Bir Telegram mesajını (metin/medya) kaynak sohbetten hedef sohbete "
            "Telegram forward olarak iletir (POST /v1/forward; job kind=forward; "
            "async). İçerik indirilip yeniden yüklenmez; sonuç mesajı senin "
            "hesabından 'forward' olarak görünür. Kaynak: `message_link` "
            "(t.me/c/<internal_id>/<msg_id>, t.me/c/<internal_id>/<topic_id>/"
            "<msg_id>, t.me/<kullanıcıadı>/<msg_id>, t.me/<kullanıcıadı>/"
            "<topic_id>/<msg_id>; http/https veya şemasız) VEYA `chat`+"
            "`message_id`; ikisi birlikte verilemez, biri zorunludur. `target` "
            "zorunlu ('me', sayısal ID, @kullanıcıadı; testlerde 'me'). `topic` "
            "(opsiyonel, >=1) hedef forum konusudur (top_msg_id). "
            "`hide_author=true` orijinal göndereni gizler (drop_author); "
            "`drop_media_captions=true` medya caption'ını atar ve "
            "`hide_author=true` gerektirir. Tek mesaj desteklenir (forward albüm/"
            "çoklu mesaj desteklemez; çoklu dosya için tg_send_album); "
            "korunan içerik iletilemez (job failed `FORWARD_NOT_ALLOWED`, "
            "retryable=false); diğer RPC hatası job failed `FORWARD_FAILED` "
            "(retryable). `wait_seconds>0` ise terminal olana kadar bekler ve "
            "{job, timed_out} döner; job failed olsa bile bu bir API hatası "
            "değildir (isError=false; job.status/error bakın). Sonuç result: "
            "{message_id, chat_id, topic, date, source, hide_author, "
            "drop_media_captions, forwarded_from, verification:{author_hidden, "
            "caption_dropped}}."
        ),
        "inputSchema": _schema(
            {
                "message_link": {
                    "type": "string",
                    "description": (
                        "Kaynak mesaj linki (t.me/c/... veya t.me/<kullanıcıadı>/...; "
                        "http/https veya şemasız). chat+message_id ile birlikte "
                        "verilemez."
                    ),
                },
                "chat": {
                    "type": "string",
                    "description": (
                        "Kaynak sohbet: 'me', sayısal ID veya @kullanıcıadı "
                        "(message_id ile birlikte)."
                    ),
                },
                "message_id": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Kaynak mesaj ID'si (chat ile birlikte).",
                },
                "target": {
                    "type": "string",
                    "description": (
                        "Hedef sohbet (zorunlu): 'me' (Kaydedilenler), sayısal ID "
                        "veya @kullanıcıadı. Testlerde yalnızca 'me' kullanın."
                    ),
                },
                "topic": {
                    "type": "integer",
                    "minimum": 1,
                    "description": (
                        "Hedef forum konu ID'si (opsiyonel; top_msg_id olarak "
                        "iletilir; hedef forum grubu olmalı)."
                    ),
                },
                "hide_author": {
                    "type": "boolean",
                    "description": (
                        "true ise orijinal gönderen gizlenir (drop_author; forward "
                        "başlığında gösterilmez). Varsayılan false."
                    ),
                },
                "drop_media_captions": {
                    "type": "boolean",
                    "description": (
                        "true ise medya caption'ı atılır (drop_media_captions); "
                        "hide_author=true olmadan kullanılamaz (422 "
                        "VALIDATION_ERROR). Varsayılan false."
                    ),
                },
                "account": _ACCOUNT_PROP,
                "idempotency_key": {
                    "type": "string",
                    "description": (
                        "1..128 karakterlik idempotency anahtarı (opsiyonel)."
                    ),
                },
                "wait_seconds": _WAIT_SECONDS_PROP,
            },
            required=["target"],
        ),
    },
    {
        "name": "tg_send_album",
        "description": (
            "1..10 yerel dosyayı TEK job'da gönderir (POST /v1/albums; job "
            "kind=album; async). `items` zorunlu dizi (1..10; her öğe "
            "`file_path` zorunlu + opsiyonel `caption`, `parse_mode`, `as`, "
            "`supports_streaming`, `thumbnail`), `target` zorunlu ('me', "
            "sayısal ID, @kullanıcıadı; testlerde 'me'). Telegram "
            "`sendMultiMedia` farklı medya sınıflarını aynı grupta kabul "
            "etmez: aynı sınıftaki öğeler (tümü video veya tümü belge; ör. 2 "
            "`.srt`) tek Telegram medya grubunda birleşir (`grouped=true`, "
            "ortak `grouped_id`); karışık sınıf (ör. video + `.srt`/`.vtt` "
            "altyazı) medya sınıfı başına ayrı ardışık mesajlarda gider "
            "(`grouped=false`, `grouped_id=null`, `result.groups`); yine tek "
            "job'dur (ikinci job/kuyruk yok; öğe sırası ve öğe başına caption "
            "korunur). Video `as=document` + `.srt` aynı grupta birleşebilir "
            "ama video oynatımı/attribute'u kaybolur (önerilmez). "
            "`.srt`/`.vtt`/`.ass`/`.ssa` auto'da doküman olarak gider; "
            "altyazının Telegram istemcisinde videoya otomatik bağlanması "
            "doğrulanmadı (ürün vaadi değildir). `dry_run` yoktur; foto öğesi "
            "ayrı gönderim türü değildir (doküman olarak gider); öğeler sırayla "
            "yüklenir (paralel dosya yükleme yok). `reply_to_message_id` yalnız "
            "ilk koşuya, `topic`/`silent` tüm koşulara uygulanır. `topic` "
            "(forum konusu), `reply_to_message_id` (hedef mesaja yanıt), "
            "`silent`, `part_size_kb` (128/256/512), `concurrency` (1..32), "
            "`account`, `idempotency_key`, `wait_seconds`. `wait_seconds>0` ise "
            "terminal olana kadar bekler ve `{job, timed_out}` döner; job failed "
            "olsa bile bu bir API hatası değildir (isError=false; "
            "job.status/error bakın). Sonuç result: `{chat_id, topic, date, "
            "count, message_ids, grouped, grouped_id, reply_to, "
            "reply_to_message_id, silent, groups:[{indexes, message_ids, "
            "grouped_id, grouped}], items:[{index, message_id, file_name, size, "
            "sha256, media_type, subtitle, grouped_id, document, verification:"
            "{size_ok, remote_size}}], verification:{count, all_size_ok, "
            "grouped}, upload_seconds, send_seconds, total_seconds, avg_mb_s, "
            "flood_waits, retries}`."
        ),
        "inputSchema": _schema(
            {
                "items": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 10,
                    "description": (
                        "Albüm öğeleri: 1..10 dosya (Telegram medya grubu öğe "
                        "sınırı 10). Aynı sınıftaki öğeler (tümü video veya tümü "
                        "belge) tek Telegram medya grubunda birleşir; karışık "
                        "sınıf (video + belge) ayrı ardışık mesajlarda gider "
                        "(yine tek job). Her öğe `file_path` (zorunlu; mutlak "
                        "önerilir, izinli kök altında) + opsiyonel `caption`, "
                        "`parse_mode`, `as`, `supports_streaming`, `thumbnail`. "
                        "Öğeler sırayla yüklenir; foto ayrı tür değildir (doküman "
                        "olur); `.srt`/`.vtt`/`.ass`/`.ssa` auto'da dokümandır."
                    ),
                    "items": {
                        "type": "object",
                        "properties": {
                            "file_path": {
                                "type": "string",
                                "description": (
                                    "Yüklenecek yerel dosyanın yolu (zorunlu; "
                                    "mutlak önerilir, göreli yollar MCP sürecinin "
                                    "çalışma dizinine göre mutlaklaştırılır; izinli "
                                    "kök altında olmalı)."
                                ),
                            },
                            "caption": {
                                "type": "string",
                                "description": (
                                    "Öğe caption'ı (opsiyonel; varsayılan boş, "
                                    "<=1024 karakter)."
                                ),
                            },
                            "parse_mode": {
                                "type": "string",
                                "enum": ["html", "md"],
                                "description": (
                                    "Caption ayrıştırma modu (html, md veya "
                                    "verilmez)."
                                ),
                            },
                            "as": {
                                "type": "string",
                                "enum": ["auto", "video", "document"],
                                "description": (
                                    "Öğe gönderim türü (varsayılan auto; "
                                    "`.srt`/`.vtt`/`.ass`/`.ssa` auto'da doküman "
                                    "olur; video için ffprobe gerekir; "
                                    "`as=document` videoyu belgeye çevirir, "
                                    "oynatım/attribute kaybolur ve `.srt` ile "
                                    "aynı grupta birleşebilir — önerilmez)."
                                ),
                            },
                            "supports_streaming": {
                                "type": "boolean",
                                "description": "Video streaming desteği (varsayılan true).",
                            },
                            "thumbnail": {
                                "type": "string",
                                "description": (
                                    "Kapak: 'auto' (varsayılan), 'none' veya izinli "
                                    "kök altında JPG yolu (video olmayanda yok "
                                    "sayılır)."
                                ),
                            },
                        },
                        "required": ["file_path"],
                        "additionalProperties": False,
                    },
                },
                "target": {
                    "type": "string",
                    "description": (
                        "Hedef sohbet (zorunlu): 'me' (Kaydedilenler), sayısal ID "
                        "veya @kullanıcıadı. Testlerde yalnızca 'me' kullanın."
                    ),
                },
                "topic": {
                    "type": "integer",
                    "minimum": 1,
                    "description": (
                        "Hedef forum konu ID'si (opsiyonel; >=1; hedef forum grubu "
                        "olmalı)."
                    ),
                },
                "reply_to_message_id": {
                    "type": "integer",
                    "minimum": 1,
                    "description": (
                        "Albümün yanıt olarak gönderileceği hedef mesaj ID'si "
                        "(opsiyonel; >=1; hedef sohbette yoksa job failed "
                        "MESSAGE_NOT_FOUND)."
                    ),
                },
                "silent": {
                    "type": "boolean",
                    "description": "true ise sessiz gönderim (bildirim üretmez). Varsayılan false.",
                },
                "part_size_kb": {
                    "type": "integer",
                    "enum": [128, 256, 512],
                    "description": "Parça boyutu KiB (128, 256 veya 512; varsayılan 512).",
                },
                "concurrency": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 32,
                    "description": "Paralel parça sayısı (1..32; varsayılan 8, en iyi 8–16).",
                },
                "account": _ACCOUNT_PROP,
                "idempotency_key": {
                    "type": "string",
                    "description": (
                        "1..128 karakterlik idempotency anahtarı (opsiyonel; "
                        "(account, 'album', key) kapsamında; aynı istek aynı job'ı "
                        "döndürür, farklı gövde 409 IDEMPOTENCY_CONFLICT)."
                    ),
                },
                "wait_seconds": _WAIT_SECONDS_PROP,
            },
            required=["items", "target"],
        ),
    },
]

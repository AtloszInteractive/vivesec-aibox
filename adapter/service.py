"""ViVeSec v2 -> RAG adapter (the AIBox external face).

Front (what the ViVeSecBox / simulator calls, ViVeSec v2):
    GET  /api/v1/status
    POST /api/v1/status                                         (preferred)
    GET  /api/v1/init/prepare                                   (mTLS bootstrap)
    POST /api/v1/init/commit  {server_crt,ca_crt,client_crt,storage_key}
    GET  /api/v1/ui-version                                     text/plain
    GET  /api/v1/ui/init       + VVS-Drive/VVS-User/VVS-Session handshake
    GET  /api/v1/ui/end        tile session closed (acknowledged only)
    POST /api/v1/index/get                    {path}
    POST /api/v1/index/get/children           {path}
    POST /api/v1/index/upsert/directory       {path}
    POST /api/v1/index/upsert/file/check      {path,size,mtime,head[,content_type]}
    POST /api/v1/index/upsert/file/content/{token}   (body = raw file bytes)
    POST /api/v1/index/upsert/acl             {path,acl}       (E03, ACL only)
    POST /api/v1/index/drop/tree              {path,keep_exact}
    POST /api/v1/ui/query                     {query,top_k}  + VVS-Drive/VVS-User
    POST /api/v1/ui/ask                       {query,top_k}  -> {job_id}  (async)
    POST /api/v1/ui/poll                      {job_id,timeout}  (long-poll result)
    POST /api/v1/ui/save                      {name,text|content_b64[,format,sources]}
                                              (format xlsx from text: the tables of the answer,
                                              answer_xlsx.py)
    POST /api/v1/ui/feedback                  {audit_id,rating[,reason,comment]}
    POST /api/v1/ui/client-log                {kind: frame-channel, app, events}  (one log line)
    GET  /api/v1/ui/files                     (session-stored generated files)
    GET  /api/v1/ui/files/download?name=...   (tunnel download fallback)
    POST /api/v1/ui/files/children            {path}  (folder listing, scope + ACL)
    POST /api/v1/ui/scope/search              {mode: active|all|pick, drives}: the user's
                                              "Search in" choice, kept per user; GET
                                              /api/v1/ui/scope returns it (`search`)
    GET  /api/v1/ui/insight                   (system view over what the caller sees)
    POST /api/v1/ui/stt                       {audio_b64,content_type,lang} -> {text}
    POST /api/v1/ui/tts                       {text,lang} -> audio bytes
    POST /api/v1/storage/unlock              {storage_key}
    POST /api/v1/identity/lifecycle          {event,user[,upn,reason,event_id]}
                                              (mutual TLS or loopback only)
    POST /api/v1/admin/acl/effective         {user[,upn,groups,roles,paths,under]}
                                              (mutual TLS or loopback only)
    POST /api/v1/ui/graph/query               {query,params[,drives]}  (E26, graph.py)
    POST /api/v1/ui/graph/status | review/list | review/decide | review/history | review/undo
                            | profile/get | profile/set | profile/suggest[/apply]
  Office agent (E30, office_task.py; workspace mode with ADAPTER_OFFICE_AGENT=on):
    POST /api/v1/ui/ask                       {query,task:{folders,files,params}[,conversation_id]}
                                              -> {job_id}
    POST /api/v1/ui/task/get | approve        {job_id}
    POST /api/v1/ui/task/answer               {job_id,answers[,folders,files]} (R-M13: files
                                              added on granted drives only)
    POST /api/v1/ui/task/refine               {job_id,query[,profile]} -> {job_id}: the
                                              result refined, read with the conversation
                                              (R-M9)
    POST /api/v1/ui/task/save                 {job_id,format: docx|xlsx|pptx|pdf}
    POST /api/v1/ui/task/suggest              {query[,conversation_id,force,drives]} (A8b:
                                              recognition and a stored file proposal)
    POST /api/v1/ui/task/proposal | dismiss   {proposal_id}
    POST /api/v1/ui/task/start                {proposal_id[,folders,files,params,drives,
                                              schedule]} -> {job_id}, never wider than the
                                              proposal's scope; `schedule` ({recurrence[,
                                              output,format,target]}) waits for the approval
                                              of the first result (F2)
    POST /api/v1/ui/task/schedule/create      {job_id,recurrence:{freq,time,...}[,output,
                                              format,target]} (F2: an approved task runs
                                              again; ViVeSecBox users only; target: a drive
                                              the caller is granted). Both kinds also take
                                              folder, name_template, notify, case_run
                                              (schedule_output.py). In the Matrix
                                              (standalone, no office agent) job_id names a
                                              finished background task of the list; its
                                              answer is saved into a room (format: docx,
                                              pdf, pptx, md)
    POST /api/v1/ui/task/schedule/list        {} -> {supported,timezone,schedules}
    POST /api/v1/ui/task/schedule/update      {schedule_id[,state: active|paused,recurrence,
                                              output,format,target]}
    POST /api/v1/ui/task/schedule/run         {schedule_id} -> {job_id}: run now, by the
                                              same rules; the next deadline stays
    POST /api/v1/ui/task/schedule/preview     {job_id|schedule_id|proposal_id[,recurrence]} or
                                              {recurrence} alone -> the next run's request,
                                              periods moved, and `runs`: the next 5 runs
                                              (rest days: `moved_from`)
    POST /api/v1/ui/task/schedule/delete      {schedule_id}
    A plain /ui/ask chat message (office_mode: chat, the default) gets the chat
    answer, with an offer (office_offer, a task's proposal in it) when it may be a
    task; with office_mode: task it is answered with a proposal (office_proposal).
  Standalone file store (E27 S5, drivestore.py; 404 in vivesecbox mode):
    GET  /api/v1/ui/store/info                (limits, scan mode, may this caller write)
    POST /api/v1/ui/store/list                {path}  (stored + indexed entries, scope + ACL)
    POST /api/v1/ui/store/upload              raw body, X-Store-Path, X-Store-Overwrite;
                                              on the tile JSON {path, overwrite, content_b64}
    GET  /api/v1/ui/store/uploads             (the caller's uploads and their state)
    POST /api/v1/ui/store/uploads/dismiss     {id}
    POST /api/v1/ui/store/mkdir               {path}
    POST /api/v1/ui/store/delete              {path}  (index first, then the disk)
    GET  /api/v1/ui/admin/system              (standalone admin, E27 S7: clamd definitions, rules file)
    GET  /api/v1/ui/admin/rooms               (rooms on disk and in the index)
    POST /api/v1/ui/admin/rooms/create        {name}
    POST /api/v1/ui/admin/rooms/delete        {path}  (an empty room only)
    POST /api/v1/ui/admin/reindex/list        (the drives one may reindex, with the latest run of each)
    POST /api/v1/ui/admin/reindex/start       {drive}  (AG8, reindex.py: its files through the index
                                              again in a heavy slot; one run per drive)
    GET  /api/v1/ui/admin/acl                 (ADAPTER_ACL_RULES content and version)
    POST /api/v1/ui/admin/acl                 {rules, base}
    GET  /api/v1/ui/admin/events?limit=N      (the file store's event log)
    POST /api/v1/ui/admin/events              {limit} (the same; the tile drops a GET's query)
    GET  /api/v1/ui/admin/templates           (E18 templates.py: DOCX frames, layout, card)
    POST /api/v1/ui/admin/templates/docx      raw .docx/.dotx body, X-Template-Name;
                                              or JSON {name, content_b64}
    POST /api/v1/ui/admin/templates/library/list | upload | rename | assign | delete
                                              (E32 S2 template_library.py, JSON bodies)
    POST /api/v1/ui/admin/templates/library/default {id|null}  the default slide master (S5)
    POST /api/v1/ui/templates/library/list    {drives?} the library templates the caller sees
    POST /api/v1/ui/admin/templates/docx/activate   {id|null}
    POST /api/v1/ui/admin/templates/docx/preview    {id?, text, title}
    POST /api/v1/ui/admin/templates/xlsx/read raw .xlsx body -> proposed layout
    POST /api/v1/ui/admin/templates/xlsx      {columns|null}
    GET  /api/v1/ui/admin/company             (E12 company_profile.py: facts, schema, reading)
    POST /api/v1/ui/admin/company/fact | state | delete | restore   {base, ...}
    POST /api/v1/ui/admin/company/settings    {base, case_ref_required}  (AB8, this app)
    GET|POST /api/v1/ui/admin/case-numbers    (casenum.py: this app's case-number mode,
                                              numbering, the next number)
    POST /api/v1/ui/admin/case-numbers/save   {base, mode?, numbering?}  (400 with `field`)
    POST /api/v1/ui/admin/case-numbers/preview {template, prefix?, start?, reset?} -> next
    GET|POST /api/v1/ui/admin/vat-rates       (vat.py: the machine's VAT rate table, shared
                                              by its apps, with a starting list to check)
    POST /api/v1/ui/admin/vat-rates/save      {base, table: {home, rates}}  (400 with `field`)
    POST /api/v1/ui/case-numbers/next         {} the next number of a new case (not taken)
    POST /api/v1/ui/case-numbers/list         {q?, offset?, limit?} the caller's earlier cases
    POST /api/v1/ui/case-numbers/validate     {case_ref} -> {valid, code}
    (a question or task with case_mode "new" is issued its number: case_ref_issued)
    GET  /api/v1/ui/admin/company/history?id= | documents?q=
    POST /api/v1/ui/admin/company/extract {paths} | extract/cancel  (proposals from documents)
    POST /api/v1/ui/admin/company/logo        {content_b64}  (R-A2 company_logo.py: PNG/JPEG)
    POST /api/v1/ui/admin/company/logo/delete {}
    POST /api/v1/ui/company/view              {} the effective facts up to the caller's
                                              clearance, the logo's description, `editable`
    POST /api/v1/ui/company/logo              {} the logo (content_b64), 404 without one
    GET  /api/v1/ui/admin/update              (E07 updates.py: what the host updater offers and does)
    POST /api/v1/ui/admin/update/install      {version}  (approve the offered release; 202)
    POST /api/v1/ui/admin/update/rollback     {restore_data}  (back to the previous release; 202)
    POST /api/v1/ui/admin/update/check        (check the channel now, at most once a minute; 202)
    GET  /api/v1/ui/admin/clamav              (Y1 clamav_defs.py: the host's definition state, uploads)
    POST /api/v1/ui/admin/clamav/upload       {name, offset, total, data}  a .cvd chunk (base64, <= 4 MiB)
    POST /api/v1/ui/admin/clamav/discard      {}  (drop the uploaded files)
    GET|POST /api/v1/ui/admin/workcalendar    (the calendar of working days the schedules use)
    POST /api/v1/ui/admin/workcalendar/save   {years:{"2028":{holidays:[...],workdays:[...]}}}
    GET|POST /api/v1/ui/admin/schedules       every schedule of this app (owner, next run, state,
                                              last outcome)
    POST /api/v1/ui/admin/schedules/pause | resume  {schedule_id}  (audited; an administrator's
                                              pause holds against its owner)
    POST /api/v1/ui/admin/clamav/download | install   {}  (freshclam / the uploaded files; 202)
    GET  /api/v1/ui/admin/power               (E70 box_power.py: the machine's status, a shutdown
                                              under way and the last one; the caller's instance jobs)
    POST /api/v1/ui/admin/power/request       {action: poweroff|reboot, mode: wait|now}, while
                                              draining {action: cancel|now}  (202; the host acts)
    GET|POST /api/v1/ui/admin/timezone        (AI26 box_timezone.py: the machine's zone, whether an
                                              administrator confirmed it, the zones the host accepts)
    POST /api/v1/ui/admin/timezone/set        {zone}  (confirm or change it; 202, the host recreates
                                              every instance's containers when it changes)
    POST /api/v1/ui/profile/get               (F1 user_profile.py: the caller's own profile)
    POST /api/v1/ui/profile/save              {profile, base}  (409 profile_changed)
    POST /api/v1/ui/profile/snooze            {}  (the "Later" of the profile reminder, kept 14 days)
The VVS-Drive header is urlsafe base64 of the UTF-8 drive path (corpus.py).
The status response carries ui-ready / fs-ready / features so the ViVeSecBox
knows when it may forward user queries (ui-ready) and start sync (fs-ready).

Identity (E02): every user endpoint resolves its caller through identity.py
(optional signed assertion in VVS-Identity, ADAPTER_IDENTITY_MODE) and refuses
users locked by a lifecycle event (lifecycle.py). ADAPTER_HTTP_SCOPE=pairing
limits the plain-HTTP listener to status/version/pairing for network peers.

Integration (E27): ADAPTER_INTEGRATION=vivesecbox (default) | standalone
(integration.py). Standalone mode requires signed tokens and turns off the
ViVeSecBox surfaces: pairing, /api/v1/index/* sync, ws-fs, SSDP, mutual TLS.
Instead the box keeps the original files itself (drivestore.py): uploads from
the UI are scanned by clamd in quarantine and indexed on the sync's RAG path.
An unknown value or an unsafe standalone configuration stops the adapter.

Access control (E03): acl.py decides which documents inside the drive scope a
caller may see (file/folder/room allow and deny lists, classification). The
RAG stores the flattened ACL per document and filters inside its queries; the
filename search, folder listing, download and system view ask the same policy.

Agentic queries are multi-turn: the conversation for a (VVS-User, VVS-Drive)
pair is kept in memory and spilled to disk on inactivity (session.py). /ui/query
answers synchronously; /ui/ask + /ui/poll are the bounded long-poll channel for
slow answers (spec sec 2.4).

Storage is a LUKS2 volume (storage.py): /storage/unlock opens+mounts it, and a
presence watchdog locks it again if no authenticated status poll arrives within
ADAPTER_WATCHDOG_SECONDS. In the default 'off' storage mode there is no LUKS
layer and the presence-lock is disabled (dev/demo deployment stays unchanged).

Back (what this adapter calls, the RAG contract in drive_sync_api_spec.txt):
    POST /index/upsert/directory   /index/upsert/file/check
    POST /index/upsert/file/content/{token}
    POST /index/drop/tree          /rag/search_context
    GET  /health  /stats

Translation responsibilities:
  * derive corpus_id from the path / VVS-Drive header (corpus.py)
  * pin tenant_id to a constant (one physical box = one customer)
  * mirror doc metadata so /index/get* (diff-sync) work (meta.py)
  * map the RAG search contexts to the ViVeSec hit shape; corpus isolation IS
    the mandatory VVS-Drive hard filter (one drive = one corpus)

The RAG service is reached over the loopback/host network and is never exposed
externally; this adapter is the only thing in front of it.
"""
import json
import atexit
import signal
import base64
import binascii
import datetime
import hashlib
import io
import ipaddress
import mimetypes
import os
import re
import ssl
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import acl  # noqa: E402
import acl_admin  # noqa: E402
import aggregate  # noqa: E402
import answer_xlsx  # noqa: E402
import analysis_checkpoint  # noqa: E402
import asked_amounts  # noqa: E402
import authlink  # noqa: E402
import box_timezone  # noqa: E402
import build_info  # noqa: E402
import clamd  # noqa: E402
import clamav_defs  # noqa: E402
import confidence  # noqa: E402
import cost_margin  # noqa: E402
import unbilled_fees  # noqa: E402
import answer_guard  # noqa: E402
import prompt_echo  # noqa: E402
import conversations  # noqa: E402
import corpus  # noqa: E402
import deck_outline  # noqa: E402
import deck_render_client  # noqa: E402
import deck_vision  # noqa: E402
import directory  # noqa: E402
import discovery  # noqa: E402
import doc_amounts  # noqa: E402
import doc_questions  # noqa: E402
import docgen  # noqa: E402
import dossier  # noqa: E402
import drivestore  # noqa: E402
import drive_choice  # noqa: E402
import drive_probe  # noqa: E402
import deep  # noqa: E402
import factory_reset  # noqa: E402
import feedback  # noqa: E402
import filestore  # noqa: E402
import full_review  # noqa: E402
import graph  # noqa: E402
import graph_catchup  # noqa: E402
import graph_context  # noqa: E402
import gpu_gate  # noqa: E402
import identity  # noqa: E402
import integration  # noqa: E402
import investigation_export  # noqa: E402
import jobstore  # noqa: E402
import lifecycle  # noqa: E402
import llm  # noqa: E402
import matrix_relay  # noqa: E402
import model_warmup  # noqa: E402
import named_files  # noqa: E402
import negative_claim  # noqa: E402
import chat_focus  # noqa: E402
import chat_followup  # noqa: E402
import cross_lingual  # noqa: E402
import office_grounding  # noqa: E402
import office_agent  # noqa: E402
import office_batch  # noqa: E402
import office_inventory  # noqa: E402
import office_task  # noqa: E402
import office_suggest  # noqa: E402
import orchestrator  # noqa: E402
import own_outputs  # noqa: E402
import people  # noqa: E402
import company_extract  # noqa: E402
import client_log  # noqa: E402
import company_logo  # noqa: E402
import company_profile  # noqa: E402
import proactive  # noqa: E402
import prose_task  # noqa: E402
import person_summary  # noqa: E402
import purpose  # noqa: E402
import casenum  # noqa: E402
import querylog  # noqa: E402
import reprocess  # noqa: E402
import recurrence  # noqa: E402
import reindex  # noqa: E402
import workcalendar  # noqa: E402
import reread  # noqa: E402
import record_access  # noqa: E402
import record_rag  # noqa: E402
import record_table  # noqa: E402
import register_compare  # noqa: E402
import register_tally  # noqa: E402
import record_pin  # noqa: E402
import linked_records  # noqa: E402
import provision  # noqa: E402
import sample_fill  # noqa: E402
import source_exclude  # noqa: E402
import source_instruction  # noqa: E402
import spelling  # noqa: E402
import schedstore  # noqa: E402
import schedule_output  # noqa: E402
import scheduler  # noqa: E402
import scope  # noqa: E402
import session  # noqa: E402
import starters  # noqa: E402
import chat_policy
import storage  # noqa: E402
import task_checks  # noqa: E402
import task_context  # noqa: E402
import task_figures  # noqa: E402
import task_report  # noqa: E402
import task_estimate  # noqa: E402
import task_schedule  # noqa: E402
import template_library  # noqa: E402
import templates  # noqa: E402
import thread_scopes  # noqa: E402
import ui_app  # noqa: E402
import updates  # noqa: E402
import box_power  # noqa: E402
import user_profile  # noqa: E402
import vat  # noqa: E402
import video_routes  # noqa: E402
import video_store  # noqa: E402
import voice  # noqa: E402
import watch  # noqa: E402
import whole_table  # noqa: E402
import workpack  # noqa: E402
import wsfs  # noqa: E402
from meta import MetaMirror, under as _under_path  # noqa: E402

# Integration mode (E27), checked before anything else is set up: an unknown
# mode or an unsafe standalone configuration stops the adapter.
try:
    INTEGRATION = integration.from_env()
except integration.ConfigError as _integration_error:
    sys.stderr.write("[adapter] refusing to start: %s\n" % _integration_error)
    raise SystemExit(2)

HOST = os.environ.get("ADAPTER_HOST", "127.0.0.1")
PORT = int(os.environ.get("ADAPTER_PORT", "8080"))
RAG_URL = os.environ.get("RAG_URL", "http://127.0.0.1:8090").rstrip("/")
RAG_API_KEY = os.environ.get("RAG_API_KEY", "")
TENANT_ID = os.environ.get("ADAPTER_TENANT_ID", "default")
META_PATH = os.environ.get("ADAPTER_META_PATH") or None
WATCHDOG_SECONDS = int(os.environ.get("ADAPTER_WATCHDOG_SECONDS", "90"))
MAX_CONTEXT_TOKENS = int(os.environ.get("ADAPTER_MAX_CONTEXT_TOKENS", "4000"))
CHAT_TOP_K_MAX = 20


def _chat_top_k(value):
    """ADAPTER_CHAT_TOP_K: the passages of an Office chat question in place of the
    request's top_k (the UI sends 5), at most CHAT_TOP_K_MAX. Unset, empty, not a
    whole number or not positive: None, the request's top_k stays."""
    try:
        k = int(str(value or "").strip())
    except ValueError:
        return None
    return min(k, CHAT_TOP_K_MAX) if k > 0 else None


OFFICE_CHAT_TOP_K = _chat_top_k(os.environ.get("ADAPTER_CHAT_TOP_K"))
# AJ16: an Office chat question in another language than its passages is searched in
# theirs too (cross_lingual.py); ADAPTER_CROSS_LINGUAL=off turns it off.
CROSS_LINGUAL = cross_lingual.enabled()
# Whole-document analysis (#analyze) feeds the ENTIRE file to the model, so it
# needs both a wider context budget and a matching model context window —
# without the latter Ollama truncates the prompt and the tail of the document
# is analysed as if it did not exist.
ANALYZE_MAX_CONTEXT_TOKENS = int(
    os.environ.get("ADAPTER_ANALYZE_MAX_CONTEXT_TOKENS", "60000"))
ANALYZE_NUM_CTX = int(os.environ.get("ADAPTER_ANALYZE_NUM_CTX", "65536") or 0)
# The RAG budgets context by a WORD-based estimate, which underestimates dense
# content badly: measured on this corpus, prose runs 4.6 chars/token but a
# firmware test log runs 1.75 (the estimate was 6.4x under, which is what
# silently overflowed the window and left no room to generate). Characters
# bound the real token count predictably, so the window is defended in chars,
# derived from the WORST measured ratio:
#   (num_ctx - num_predict - prompt overhead) * 1.75 ~= 109k chars at 65536.
ANALYZE_MAX_CHARS = int(os.environ.get("ADAPTER_ANALYZE_MAX_CHARS", "100000"))
# E10a: a document larger than that window is analysed in full, part by part
# (deep.read_document) instead of being cut. Only "off" restores the cut; the
# token bound caps what is fetched of one document (beyond it: "partial").
ANALYZE_FULL = (os.environ.get("ADAPTER_ANALYZE_FULL", "on") or "on").strip().lower() != "off"
ANALYZE_DOC_MAX_TOKENS = max(1000, int(
    os.environ.get("ADAPTER_ANALYZE_DOC_MAX_TOKENS", "3000000") or 3000000))
ANALYZE_DEFAULT_TASK = ("Analyse the document: its purpose, parties, key facts, obligations, "
                        "dates, amounts, risks and conclusions.")
# A structured analysis is never this short; anything shorter means generation
# was starved of context window.
ANALYZE_MIN_ANSWER_CHARS = int(
    os.environ.get("ADAPTER_ANALYZE_MIN_ANSWER_CHARS", "120"))
# Cap on `#search files:` hits. Browsing goes through /ui/files/children, so
# this only bounds the flat filename lookup.
FILE_SEARCH_LIMIT = int(os.environ.get("ADAPTER_FILE_SEARCH_LIMIT", "2000"))
# Upper bound of mirror entries one /ui/insight call walks per drive.
INSIGHT_SCAN_LIMIT = int(os.environ.get("ADAPTER_INSIGHT_SCAN_LIMIT", "200000"))
UI_VERSION = (os.environ.get("ADAPTER_UI_VERSION", "latest") or "latest").strip()
# The tile's UI asks its readiness here (P8): the ViVeSecBox relays only /api/v1/ui/*.
UI_STATUS_PATH = "/api/v1/ui/status"
UI_END_PATH = "/api/v1/ui/end"


# Explicit content types for the RAG-supported formats where stdlib mimetypes is
# unreliable or missing (e.g. markdown). Extension -> MIME.
_EXT_CONTENT_TYPE = {
    ".md": "text/markdown", ".markdown": "text/markdown",
    ".txt": "text/plain", ".text": "text/plain", ".log": "text/plain",
    ".rst": "text/x-rst", ".csv": "text/csv", ".tsv": "text/tab-separated-values",
    ".json": "application/json", ".yaml": "application/x-yaml", ".yml": "application/x-yaml",
    ".ini": "text/plain", ".xml": "application/xml",
    ".pdf": "application/pdf", ".rtf": "application/rtf",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".ppt": "application/vnd.ms-powerpoint",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".xls": "application/vnd.ms-excel",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".html": "text/html", ".htm": "text/html",
    ".odt": "application/vnd.oasis.opendocument.text",
    ".ods": "application/vnd.oasis.opendocument.spreadsheet",
    ".odp": "application/vnd.oasis.opendocument.presentation",
    ".eml": "message/rfc822", ".msg": "application/vnd.ms-outlook",
    ".zip": "application/zip",
}


def _content_type_from_head(head_b64):
    """Best-effort magic-byte sniff for an extensionless file's head sample."""
    if not head_b64:
        return None
    try:
        head = base64.b64decode(head_b64)
    except Exception:  # noqa: BLE001
        return None
    if not head:
        return None
    if head.startswith(b"%PDF"):
        return "application/pdf"
    if head[:4] == b"PK\x03\x04":
        return "application/zip"  # docx/xlsx/pptx container; extension disambiguates
    if head.startswith(b"{\\rtf"):
        return "application/rtf"
    if b"\x00" in head:
        return "application/octet-stream"
    try:
        head.decode("utf-8")
        return "text/plain"
    except UnicodeDecodeError:
        return "application/octet-stream"


def resolve_content_type(path, head_b64, supplied):
    """Determine a file's content type for the RAG /check call.

    Priority: the ViVeSecBox-supplied content_type (authoritative, if it sends
    one) > the file extension > a magic-byte sniff of the head sample >
    application/octet-stream. This lets the adapter fill the field in itself
    when the box does not provide it.
    """
    if supplied and str(supplied).strip():
        return str(supplied).strip()
    ext = os.path.splitext(path)[1].lower()
    if ext in _EXT_CONTENT_TYPE:
        return _EXT_CONTENT_TYPE[ext]
    guessed, _ = mimetypes.guess_type(path)
    if guessed:
        return guessed
    return _content_type_from_head(head_b64) or "application/octet-stream"


def _parse_features(raw):
    """Feature flags = the agent types this box is licensed for (from the
    ViVeSecBox license). 'basic' is always implicitly available."""
    out = ["basic"]
    for item in (raw or "").replace(";", ",").split(","):
        item = item.strip()
        if item and item not in out:
            out.append(item)
    return out


# Licensed agent types (comma-separated), e.g. "accounting,hr". 'basic' implicit.
FEATURES = _parse_features(os.environ.get("ADAPTER_FEATURES", ""))

# Encrypted-storage layer (LUKS2 or 'off'). fs-ready = unlocked & present.
STORAGE = storage.StorageManager.from_env()

# mTLS provisioning (init/prepare + init/commit; spec sec 1). The committed PKI
# material lives under ADAPTER_PKI_DIR; ADAPTER_TLS=on serves mutual TLS once
# initialized (init itself is always HTTP).
PKI_DIR = os.environ.get("ADAPTER_PKI_DIR", "/data/pki")
TLS_HOSTNAME = os.environ.get("ADAPTER_TLS_HOSTNAME") or provision.HOSTNAME
PROVISIONER = provision.Provisioner(PKI_DIR, hostname=TLS_HOSTNAME)
TLS_ENABLED = (os.environ.get("ADAPTER_TLS", "") or "").strip().lower() in ("1", "true", "yes", "on")
# The ViVeSecBox does init over plain HTTP and everything else over mTLS, so one
# process serves both ports; a second container would fight over the mirror file.
TLS_PORT = int(os.environ.get("ADAPTER_TLS_PORT", "443"))
_TLS_SERVER = [None]
_TLS_LOCK = threading.Lock()
# Presence-lock enforcement: only meaningful when there is real storage to
# protect. 'auto' -> enforce iff a LUKS volume is configured; 'on'/'off' override.
_WD_MODE = (os.environ.get("ADAPTER_WATCHDOG_ENABLED", "auto") or "auto").strip().lower()
WATCHDOG_ENFORCES = (_WD_MODE == "on") or (_WD_MODE == "auto" and STORAGE.mode != "off")
# Set once the watchdog has locked the box after losing the ViVeSecBox presence;
# cleared only by a successful /storage/unlock.
_PRESENCE_LOST = [False]
# Armed by the first authenticated status poll (and re-armed on unlock).
_WD_ARMED = [False]

CONTENT_PREFIX = "/api/v1/index/upsert/file/content/"

try:
    META_SAVE_DELAY = max(0.0, float(os.environ.get("ADAPTER_META_SAVE_DELAY", "2") or 0))
except ValueError:
    META_SAVE_DELAY = 0.0  # invalid: save synchronously, the safest
MIRROR = MetaMirror(persist_path=META_PATH, save_delay=META_SAVE_DELAY)
atexit.register(MIRROR.flush)
_LAST_STATUS_TS = [time.time()]
# Maps a pending RAG upload token -> the path it belongs to, so the mirror can
# be finalized when the content is committed.
_TOKEN_PATHS = {}

# Read scope: which drives one request may search. Without the box header the
# scope is the active VVS-Drive, so the default behaviour is the single-drive
# one; the entitlements file grants drives by hand where the ViVeSecBox does
# not send the header.
ENTITLEMENTS = scope.Entitlements.from_env()
SCOPE_ALL_DRIVES = (os.environ.get("ADAPTER_SCOPE_ALL_DRIVES", "").strip().lower()
                    in ("1", "on", "true", "yes"))
# Unset means on; any value other than an "on" spelling turns it off.
SCOPE_BOX_PROBE = (os.environ.get("ADAPTER_SCOPE_BOX_PROBE", "on").strip().lower()
                   in ("1", "on", "true", "yes"))
_BOX_PROBE_TIMEOUT = 10.0


def _box_probe_fetch(user, path):
    try:
        header, _content = WSFS.get_file(
            user, path, timeout=min(GETFILE_TIMEOUT, _BOX_PROBE_TIMEOUT))
    except wsfs.ChannelError as e:
        raise drive_probe.ChannelDown(str(e))
    return header


def _box_probe_candidates():
    roots = [root for root in _known_drive_roots() if not corpus.is_local(root)]
    return drive_probe.probe_files(MIRROR.files(), roots)


DRIVE_PROBE = drive_probe.DriveProbe(
    _box_probe_fetch, _box_probe_candidates,
    ttl=drive_probe.parse_ttl(os.environ.get("ADAPTER_SCOPE_BOX_PROBE_TTL",
                                             str(drive_probe.DEFAULT_TTL))),
    log=lambda message: sys.stderr.write("[adapter] scope: %s\n" % message))


def _box_probe_for(headers, caller):
    """The box probe as a scope source, offered only when the ViVeSecBox named
    no drive: a request that names one keeps its documented sources."""
    if not SCOPE_BOX_PROBE or not integration.vivesecbox_surfaces(INTEGRATION):
        return None
    if caller is not None and caller.local:
        return None
    try:
        drive = corpus.decode_vvs_drive(headers.get("VVS-Drive") or "")
    except ValueError:
        return None
    return DRIVE_PROBE.drives_for if _no_drive(drive) else None


def _known_drive_roots():
    """Every drive root the mirror has seen. Demo-only scope source: it has no
    per-user filtering, so it must never be enabled on a real deployment."""
    prefix = corpus.norm(corpus.DRIVE_PREFIX)
    return [corpus.norm(entry.get("path") or "")
            for entry in MIRROR.get_children(prefix) if not entry.get("file")]


def _scope_sources(headers, user, caller=None):
    asserted = caller.drives if caller is not None else None
    linked = None
    if caller is not None and caller.local:
        asserted = _web_drives(caller)
    elif caller is not None and TWO_CHANNEL:
        linked = _linked_rooms(caller)
    return dict(
        other_drives_header=headers.get(scope.HEADER_OTHER_DRIVES), user=user,
        entitlements=ENTITLEMENTS,
        all_drives=_known_drive_roots if SCOPE_ALL_DRIVES else None,
        on_warning=lambda message: sys.stderr.write("[adapter] scope: %s\n" % message),
        asserted_drives=asserted, linked_rooms=linked,
        box_probe=_box_probe_for(headers, caller))


def _resolve_scope(headers, user, drive, caller=None):
    return scope.resolve_request(drive, **_scope_sources(headers, user, caller))


def _granted_drives(headers, user, caller=None):
    """The drives the caller may read when the box names no active drive."""
    return scope.granted_drives(**_scope_sources(headers, user, caller))[0]


def _web_drives(caller):
    """Every drive a local (web-channel) caller may read: the box's own rooms
    its token grants, and -- once linked to a ViVeSecBox user -- that user's
    drives from the entitlements file, read on every request (never cached).
    A Matrix tunnel caller whose token names its ViVeSecBox user (the app
    switcher of a paired box, AUTH_TUNNEL_PAIRED_BOX) also gets the drives that
    box confirms for that user (the box probe, as a tile request without a
    drive list gets them; Y2). A web sign-in never does."""
    drives = []
    for raw in caller.drives or ():
        root = corpus.norm(str(raw or ""))
        if corpus.is_local(root) and root not in drives:
            drives.append(root)
    box = []
    if caller.vvs_user and ENTITLEMENTS is not None:
        box.extend(ENTITLEMENTS.drives_for(caller.vvs_user))
    if caller.vvs_user and getattr(caller, "tunnel", False) and SCOPE_BOX_PROBE \
            and integration.vivesecbox_surfaces(INTEGRATION):
        box.extend(DRIVE_PROBE.drives_for(caller.vvs_user))
    for raw in box:
        root = corpus.norm(str(raw or ""))
        try:
            corpus.corpus_id_of_drive(root)
        except ValueError:
            continue
        if not corpus.is_local(root) and root not in drives:
            drives.append(root)
    return drives


def _vvs_account(caller):
    """The local account behind a ViVeSecBox (mTLS) caller of a paired box --
    the one the tunnel signs that user in as, created on first use like the
    Matrix's tunnel sign-in -- with its roles, groups and rooms in this app;
    None when it has none or the auth service cannot be asked (fail closed).
    Asked once per request, never cached across requests."""
    if not (TWO_CHANNEL and LINK.enabled) or caller is None or caller.local or not caller.user:
        return None
    account = getattr(caller, "account", False)
    if account is False:
        found = LINK.account(caller.user, getattr(caller, "vvs_owner", False))
        account = found if found.get("username") else None
        caller.account = account
    return account


def _actor_label(caller):
    """Who a record shows as its author: one readable name per person (the linked local
    account's display name, else the identity's own name), not the id of the channel the
    person came in by (`local:anna` on the web channel, a ViVeSecBox user id on the
    tunnel)."""
    account = _vvs_account(caller)
    name = str((account or {}).get("display_name") or getattr(caller, "name", "") or "").strip()
    if name:
        PEOPLE.remember(caller.user, name)
        return name[:120]
    user = str(caller.user or "")
    return user[len(identity.LOCAL_USER_PREFIX):] if user.startswith(identity.LOCAL_USER_PREFIX) \
        else user


def _named_events(events):
    """AI13: the event log shows people by name: the actor and the owner an entry names,
    read-time, so older entries (written with the id) and a renamed person follow."""
    out = []
    for entry in events:
        entry = dict(entry)
        for key in ("user", "owner"):
            if isinstance(entry.get(key), str):
                entry[key] = PEOPLE.display(entry[key])
        out.append(entry)
    return out


def _linked_rooms(caller):
    """The local rooms of the account behind a ViVeSecBox caller (_vvs_account)."""
    if not corpus.LOCAL_PREFIX:
        return []
    account = _vvs_account(caller)
    rooms = []
    for raw in (account or {}).get("drives") or ():
        root = corpus.norm(raw)
        if corpus.is_local(root) and root != corpus.LOCAL_PREFIX and root not in rooms:
            rooms.append(root)
    return rooms


# Identity (E02). The ViVeSecBox owns users; the box verifies what it is told.
IDENTITY = identity.Verifier.from_env()
DIRECTORY = directory.from_env()
LIFECYCLE = lifecycle.LifecycleStore.from_env()
# Two channels (P3): on a paired box with mutual TLS the ViVeSecBox calls over
# mTLS and vouches for its users in VVS-* headers; every other caller comes
# through the box's own web front with a token of the auth service and becomes
# a local user (identity.Identity.as_local). Standalone mode has one channel.
TWO_CHANNEL = TLS_ENABLED and integration.vivesecbox_surfaces(INTEGRATION)
WEB_IDENTITY = identity.web_verifier(IDENTITY, two_channel=TWO_CHANNEL)
LINK = authlink.AuthLink.from_env()
# The user administration a ViVeSecBox user with an administrator account may
# reach over mTLS (Handler._auth_admin): the login gate's list
# (src/lib/auth/gate.server.ts ADMIN_ACTIONS) without the directory, which
# belongs to the main app.
AUTH_ADMIN_PREFIX = "/api/v1/ui/auth/admin/"
AUTH_ADMIN_ACTIONS = frozenset(("users", "users/create", "users/update", "users/delete",
                                "users/reset-totp", "users/unlock", "users/reset-password",
                                "users/unlink", "events", "system"))
# Fields only the adapter sets on such a call.
AUTH_ADMIN_RESERVED = ("session", "vvs_user", "vvs_session", "client", "app", "owner")
MAX_AUTH_ADMIN_BODY = 64 * 1024
# The Matrix AI on the Office AI tile (matrix_relay.py): paired, mutual TLS only.
MATRIX_RELAY = matrix_relay.Relay.from_env()

HTTP_SCOPE_FULL = "full"
HTTP_SCOPE_PAIRING = "pairing"
# What a network peer may reach over plain HTTP in the pairing scope: the
# ViVeSecBox needs status and init before it holds a client certificate, and
# the fleet overview reads the version. Everything else waits for mutual TLS.
PAIRING_ROUTES = frozenset([
    ("GET", ""), ("GET", "/api/v1/status"), ("POST", "/api/v1/status"),
    ("GET", "/api/v1/version"), ("POST", "/api/v1/version"),
    ("GET", "/api/v1/ui-version"),
    ("GET", "/api/v1/init/prepare"), ("POST", "/api/v1/init/commit"),
])


def _parse_http_scope(raw):
    value = (raw or "").strip().lower()
    if not value:
        return HTTP_SCOPE_FULL
    if value in (HTTP_SCOPE_FULL, HTTP_SCOPE_PAIRING):
        return value
    sys.stderr.write("[adapter] unknown ADAPTER_HTTP_SCOPE %r -> %s\n"
                     % (raw, HTTP_SCOPE_PAIRING))
    return HTTP_SCOPE_PAIRING


HTTP_SCOPE = _parse_http_scope(os.environ.get("ADAPTER_HTTP_SCOPE"))
# Set by a reverse proxy on a relayed request (the box-hosted UI sets
# X-Forwarded-Host); such a request is not a local process even on loopback.
_FORWARDED_HEADERS = ("Forwarded", "X-Forwarded-For", "X-Forwarded-Host", "X-Real-IP")


def _user_locked(*users):
    """Lifecycle state of a user ('deleted'/'suspended'/'revoked'), None when
    active; 'unavailable' when the persisted state cannot be read."""
    try:
        return LIFECYCLE.state_of(users)
    except lifecycle.LifecycleUnavailable:
        return "unavailable"


def identity_settings():
    return dict(IDENTITY.settings(), http_scope=HTTP_SCOPE,
                directory=DIRECTORY.settings(), lifecycle=LIFECYCLE.stats(),
                two_channel=TWO_CHANNEL,
                web=WEB_IDENTITY.settings() if WEB_IDENTITY is not None else None,
                link=LINK.enabled)


# Document-level access control (E03). One policy, evaluated against the sync
# ACLs kept in the mirror; the RAG keeps the flattened result per document and
# applies the caller's access inside its queries.
ACL = acl.Policy.from_env()
# `generation` counts incremental ACL pushes: a full resync that overlapped
# one may have re-sent an older ACL, so it does not mark itself complete.
_ACL_SYNC = {"fingerprint": None, "generation": 0}
_ACL_SYNC_LOCK = threading.Lock()
_ACL_GENERATION_LOCK = threading.Lock()
# Incremental pushes compute and send under one lock, so a later change is
# never overtaken by an earlier push that computed before it.
_ACL_PUSH_LOCK = threading.Lock()
ACL_PUSH_BATCH = 1000


def _acl_identity(caller):
    """Whom the document ACL judges. A local caller linked to a ViVeSecBox user
    reads as that user (the box's ACLs name it); an unlinked one only as itself,
    without memberships (fail closed for group rules)."""
    if caller is None or not caller.local:
        return caller
    if caller.vvs_user:
        return identity.Identity(caller.vvs_user, identity.SOURCE_HEADER)
    return identity.Identity(caller.user, identity.SOURCE_HEADER)


def _directory_info(caller):
    """Groups and roles of a caller for the UI and the role checks: a local
    caller's are the application grants its verified token carries; a
    ViVeSecBox caller's also those of its local account (_vvs_account)."""
    if caller is not None and caller.local:
        return directory.DirectoryInfo(directory.SOURCE_TOKEN, caller.groups, caller.roles)
    info = DIRECTORY.lookup(caller)
    account = _vvs_account(caller)
    if account is None:
        return info
    groups, roles = list(account["groups"]), list(account["roles"])
    if info is not None and info.error is None:
        groups += [g for g in info.groups if g not in groups]
        roles += [r for r in info.roles if r not in roles]
    return directory.DirectoryInfo(directory.SOURCE_TOKEN, groups, roles)


def _access_of(caller):
    """The access context of a caller; a directory error leaves the group
    membership unknown, which acl.py treats fail-closed."""
    if caller is None:
        return ACL.access_for(None, None, None)
    subject = _acl_identity(caller)
    return ACL.access_for(subject.user, subject.upn, DIRECTORY.lookup(subject))


def _local_principals(user, roles):
    principals = [acl.normalize_principal("user:%s" % user)]
    principals += [acl.normalize_principal("role:%s" % role) for role in roles]
    return acl.Access([p for p in principals if p], 0, True)


def _app_access(caller):
    """The application-level principals of a caller (administrator, store
    writer). A local caller has its own: its user id and the roles of its
    token, never the linked ViVeSecBox user's. A ViVeSecBox caller with a local
    account (_vvs_account) has that account's -- the same as on the web
    channel, never the ViVeSecBox user's directory roles; without an account
    its document access context, which the paired checks never let write or
    administer."""
    if caller is not None and caller.local:
        return _local_principals(caller.user, caller.roles)
    account = _vvs_account(caller)
    if account is not None:
        return _local_principals(identity.LOCAL_USER_PREFIX + account["username"], account["roles"])
    return _access_of(caller)


def _visible(access):
    """`path -> bool` for one request."""
    return ACL.checker(access, MIRROR.acl_of)


def _review_int(payload, key, default):
    """A paging number of a review call; anything odd falls back to the default
    (the graph checks the range)."""
    value = payload.get(key, default)
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 \
        else default


def _graph_wait(payload, default):
    """A `wait` the graph holds the answer for, kept under this client's own
    timeout: a longer one would turn a running import into 'graph unreachable'."""
    return min(_review_int(payload, "wait", default), max(0, int(GRAPH.timeout) - 15))


def _flat_acl(path):
    return ACL.effective(path, MIRROR.acl_of).as_rag()


def _push_acl(paths):
    """Send the flattened ACL of `paths` to the RAG (metadata only, nothing is
    re-embedded), grouped per corpus. Returns the number of updated docs."""
    cache = {}
    groups = {}
    for path in paths:
        try:
            corpus_id = corpus.corpus_id_of_path(path)
        except ValueError:
            continue
        groups.setdefault(corpus_id, []).append(
            {"path": path, "acl": ACL.effective(path, MIRROR.acl_of, cache).as_rag()})
    updated = 0
    for corpus_id, entries in groups.items():
        GRAPH_FORWARD.acl(corpus_id, entries)
        for start in range(0, len(entries), ACL_PUSH_BATCH):
            res = rag_post_json("/index/acl/update", {
                "corpus_id": corpus_id, "tenant_id": TENANT_ID,
                "entries": entries[start:start + ACL_PUSH_BATCH]})
            updated += int(res.get("updated") or 0)
    return updated


def _acl_resync(force=False):
    """Align every document's ACL in the RAG with the policy. Runs at start-up,
    after a rules-file change and after a failed incremental push; until it
    succeeds, the per-result check in _answer keeps answers safe."""
    with _ACL_SYNC_LOCK:
        fingerprint = ACL.fingerprint()
        if not force and _ACL_SYNC["fingerprint"] == fingerprint:
            return None
        with _ACL_GENERATION_LOCK:
            generation = _ACL_SYNC["generation"]
        updated = _push_acl(MIRROR.paths_under(corpus.norm(corpus.DRIVE_PREFIX)))
        with _ACL_GENERATION_LOCK:
            if _ACL_SYNC["generation"] == generation:
                _ACL_SYNC["fingerprint"] = fingerprint
            else:
                # An incremental push ran meanwhile; this pass may have sent an
                # ACL computed before it. Stay incomplete: the loop runs again.
                _ACL_SYNC["fingerprint"] = None
        sys.stderr.write("[adapter] acl: resynced %d document ACL(s)\n" % updated)
        return updated


def _acl_resync_needed():
    """Make the next _acl_loop pass a full resync (and void a running one)."""
    with _ACL_GENERATION_LOCK:
        _ACL_SYNC["generation"] += 1
        _ACL_SYNC["fingerprint"] = None


def _acl_changed(path):
    """A node ACL changed: push it and everything below it. A failed push
    schedules a full resync instead of failing the sync call."""
    with _ACL_GENERATION_LOCK:
        _ACL_SYNC["generation"] += 1
    try:
        with _ACL_PUSH_LOCK:
            _push_acl(MIRROR.paths_under(path))
    except Exception as e:  # noqa: BLE001
        _acl_resync_needed()
        sys.stderr.write("[adapter] acl push failed (%s): full resync scheduled\n" % e)


def _visible_contexts(contexts, access):
    """Second line of defence. The RAG already filtered, but its copy of the
    ACL can lag the mirror (rules edited, push pending): a context the policy
    hides is dropped here and logged. The protected part of a structured
    record (E29) never goes into the RAG; should one turn up, it is dropped
    for everyone."""
    contexts = [c for c in contexts if not _protected_record_path(c.get("source_path") or "")]
    if access is None or not access.enforced:
        return contexts
    check = _visible(access)
    kept = []
    for context in contexts:
        if check(context.get("source_path") or ""):
            kept.append(context)
        else:
            sys.stderr.write("[adapter] acl: dropped a context the RAG returned (stale ACL)\n")
    return kept


def _acl_loop():
    """Retry the ACL resync until the RAG is reachable, then follow changes."""
    while True:
        try:
            _acl_resync()
        except Exception as e:  # noqa: BLE001
            sys.stderr.write("[adapter] acl resync failed: %s\n" % e)
        time.sleep(30)


# Relationship analysis (E26): internal graph service, off unless GRAPH_URL is set.
GRAPH = graph.GraphClient.from_env()
# The relation count behind the typical questions (E33) must not hold up a fresh chat.
STARTERS_TIMEOUT = 10
GRAPH_FORWARD = graph.Forwarder.from_env(GRAPH, _flat_acl)
# E29: the open text of structured records whose source the profile marks `rag`
# (the intelligence log, ODIN), kept in the RAG in line with the graph.
RECORD_RAG = record_rag.RecordRag(lambda path, body: GRAPH.post(path, body),
                                  lambda path, body: rag_post_json(path, body), _flat_acl,
                                  corpus.corpus_id_of_path, TENANT_ID, _acl_changed)
_RECORD_RAG_JOBS = set()


def _protected_record_path(path):
    return "/%s/" % record_rag.RECORDS_DIR in path and "/~protected/" in path


def _record_path(path):
    """A structured record's RAG path (<folder>/~records/<source>/<name>): no
    file stands behind it."""
    return "/%s/" % record_rag.RECORDS_DIR in path
# Reprocessing after a profile change fetches each file again: from the
# ViVeSecBox (ws-fs), or -- on a development box without that channel -- from
# this mirror of the drives (<dir>/<drive>/... for /storage/drives/<drive>/...).
REPROCESS_SOURCE_DIR = (os.environ.get("ADAPTER_REPROCESS_SOURCE_DIR", "") or "").strip()


def _reprocess_fetch(user, path):
    """A file's content for reprocessing; None when it no longer exists."""
    if _store_video(path):
        return None
    if _store_holds(path):
        try:
            data = STORE.read_bytes(path)
        except drivestore.StoreError:
            data = None
        if data is not None:
            return data
    if REPROCESS_SOURCE_DIR:
        root = os.path.realpath(REPROCESS_SOURCE_DIR)
        prefix = corpus.DRIVE_PREFIX.rstrip("/") + "/"
        if not path.startswith(prefix):
            return None
        local = os.path.realpath(os.path.join(root, path[len(prefix):]))
        if not local.startswith(root + os.sep) or not os.path.isfile(local):
            return None
        with open(local, "rb") as handle:
            return handle.read()
    if INTEGRATION == integration.MODE_STANDALONE or corpus.is_local(path):
        # No ViVeSecBox to ask: what the box does not hold is gone.
        return None
    if (user or "").casefold().startswith(identity.LOCAL_USER_PREFIX):
        # A local account has no ViVeSecBox identity of its own to fetch with.
        raise reprocess.ReprocessError("ViVeSecBox files cannot be fetched for a local user")
    try:
        header, content = WSFS.get_file(user, path, timeout=GETFILE_TIMEOUT)
    except wsfs.ChannelError as e:
        raise reprocess.ReprocessError("ViVeSecBox not connected: %s" % e)
    error = (header or {}).get("error")
    if error in ("not-found", "missing"):
        return None
    if error:
        raise RuntimeError(error)
    return content or None


def _reprocess_source():
    """Where _reprocess_fetch reads: the standalone store, the development
    mirror or the ViVeSecBox (ws-fs)."""
    if INTEGRATION == integration.MODE_STANDALONE and STORE.enabled:
        return "store"
    return "local" if REPROCESS_SOURCE_DIR else "ws-fs"


def _reprocess_source_ready():
    return _reprocess_source() != "ws-fs" or WSFS.connected()


REPROCESS = reprocess.Reprocessor(GRAPH, GRAPH_FORWARD, _reprocess_fetch)
# (user, corpus ids, folder) -> (when, {(corpus_id, path)} the graph holds, how
# many): the reprocessing panel polls every few seconds, the list is the scope.
_GRAPH_PATHS = {}
GRAPH_PATHS_TTL = 30.0


def _graph_absent(known, req_scope, visible, prefix=""):
    """Synced files of the scope the graph holds no document for -- the forward
    queue was full during a large sync, the graph was down, an extraction
    failed. They go first in a reprocessing run (sorted by path)."""
    out = []
    for item in MIRROR.files():
        path = item["path"]
        if prefix and not _under_path(path, prefix):
            continue
        if os.path.splitext(path)[1].lower() not in graph.GRAPH_EXTS:
            continue
        if _own_output(path):
            continue
        size = item.get("size")
        if size is not None and (size <= 0 or size > GRAPH_FORWARD.max_file_bytes):
            continue
        if not req_scope.contains_path(path) or not visible(path):
            continue
        try:
            corpus_id = corpus.corpus_id_of_path(path)
        except ValueError:
            continue
        if (corpus_id, path) in known:
            continue
        out.append({"doc_id": corpus.doc_id_of(TENANT_ID, corpus_id, path),
                    "corpus_id": corpus_id, "source_path": path, "profile": None,
                    "absent": True})
    out.sort(key=lambda d: d["source_path"])
    return out
# Who may change the shared graph (merge people, edit the domain profile). Empty:
# nobody through the UI.
GRAPH_ADMINS = frozenset(u.strip().casefold() for u in
                         os.environ.get("ADAPTER_GRAPH_ADMINS", "").split(",") if u.strip())


def _leader_roles(raw):
    """The directory/token roles of a leader; unset or empty: "leader", "off": none."""
    raw = (raw or "leader").strip()
    if raw.lower() == "off":
        return frozenset()
    return frozenset(r.strip().casefold() for r in raw.split(",") if r.strip())


# Who sees everyone's query log (BV, 2026-11-13: a leader; an analyst sees their
# own records): the users named here, or a verified role of the caller.
LEADERS = frozenset(u.strip().casefold() for u in
                    os.environ.get("ADAPTER_LEADERS", "").split(",") if u.strip())
LEADER_ROLES = _leader_roles(os.environ.get("ADAPTER_LEADER_ROLES"))
# Roles that may load structured exports (E28) besides the graph administrators:
# unset: "leader", "off": graph administrators only, e.g. "leader,analyst".
GRAPH_IMPORT_ROLES = _leader_roles(os.environ.get("ADAPTER_GRAPH_IMPORT_ROLES"))
# Documents listed at most by one /ui/index/skipped answer (the counts cover all).
SKIPPED_LIST_LIMIT = 500
# Plain chat questions get the graph's relations among the named entities;
# only an explicit off disables it.
GRAPH_CHAT = (os.environ.get("ADAPTER_GRAPH_CHAT", "on").strip().lower() != "off")
GRAPH_FACTS = graph_context.GraphFacts(
    lambda: GRAPH, max_facts=max(1, int(os.environ.get("ADAPTER_GRAPH_CHAT_FACTS", "12") or 12)))

APP_WORKSPACE = "workspace"
APP_ANALYST = "analyst"


def _parse_app_mode(raw):
    """workspace: drive browser + quick actions (the original box). analyst:
    chat + relationships only; quick actions and folder browsing are refused.
    An unknown value takes the narrower analyst mode."""
    value = (raw or "").strip().lower()
    if not value:
        return APP_WORKSPACE
    if value in (APP_WORKSPACE, APP_ANALYST):
        return value
    sys.stderr.write("[adapter] unknown ADAPTER_APP_MODE %r -> %s\n" % (raw, APP_ANALYST))
    return APP_ANALYST


APP_MODE = _parse_app_mode(os.environ.get("ADAPTER_APP_MODE"))
UI_LANGUAGES = ("en", "hu", "da", "de")


def _parse_ui_language(raw):
    """The screen language a new user starts with (they can still switch).
    Empty or unknown: none, and the browser's language decides."""
    value = (raw or "").strip().lower()
    if value and value not in UI_LANGUAGES:
        sys.stderr.write("[adapter] unknown ADAPTER_UI_LANGUAGE %r -> browser language\n" % raw)
        return ""
    return value


UI_LANGUAGE = _parse_ui_language(os.environ.get("ADAPTER_UI_LANGUAGE"))
ORCHESTRATOR_MAX_FACTS = max(1, int(os.environ.get("ADAPTER_ORCHESTRATOR_MAX_FACTS", "40") or 40))
# Proactive chat (proactive.py): next-question suggestions and evidence
# observations under an analyst answer. Only "off" switches them off.
PROACTIVE = (os.environ.get("ADAPTER_PROACTIVE", "on") or "on").strip().lower() != "off"
# The language of box-made texts when neither the question nor the answer shows
# one; anything but hu/en/da/de means English.
DEFAULT_LANG_CODE = (os.environ.get("ADAPTER_DEFAULT_LANG", "en") or "en").strip().lower()
if DEFAULT_LANG_CODE not in ("hu", "en", "da", "de"):
    DEFAULT_LANG_CODE = "en"
# The analyst planner may read EVERY passage that names its terms (deep.py), a
# 1-3 minute job that holds the heavy slot. Only "off" disables it.
DEEP_READ = (os.environ.get("ADAPTER_DEEP_READ", "on") or "on").strip().lower() != "off"
# Test 8 (X4): an analyst question for a count or a total of records ("how many
# claims in 2026 Q4, and their total") is counted over every row of the table
# it names (register_tally.py), not over the few passages a search returns.
# Only "off" switches it off.
REGISTER_TALLY = (os.environ.get("ADAPTER_REGISTER_TALLY", "on") or "on").strip().lower() != "off"
# X16 (test 8): the passages that write a record identifier the chat question names
# ("ML-2026-0456") go into its context by exact match (record_pin.py), the record's row
# first. Only "off" switches it off.
RECORD_PIN = (os.environ.get("ADAPTER_RECORD_PIN", "on") or "on").strip().lower() != "off"
# 52/10 (AJ10): an analyst question over an imported register whose source keeps its
# rows (`table`) is computed on every visible row (record_table.py): grouping, time
# windows, distinct counts. Only "off" switches it off.
RECORD_TABLE = record_table.enabled(os.environ.get("ADAPTER_RECORD_TABLE"))
RECORD_TABLE_ROWS = record_table.max_rows(os.environ.get("ADAPTER_RECORD_TABLE_ROWS"))
# The rows and loaded tables of the last registers asked (per request and graph
# revision): only the first question after an import waits for them. 0 keeps none.
RECORD_TABLE_CACHE = record_table.Cache(
    record_table.cache_size(os.environ.get("ADAPTER_RECORD_TABLE_CACHE")))
# Seconds one query of the table tool may run (a time window over 200000 records).
RECORD_TABLE_SQL_TIMEOUT = record_table.sql_timeout(
    os.environ.get("ADAPTER_RECORD_TABLE_SQL_TIMEOUT"))
# 54/1 (AL1): seconds the analyst planning rounds and tools of one question share
# (orchestrator.analyst_budget); the answer is then made from what was worked out.
ANALYST_BUDGET = orchestrator.analyst_budget(os.environ.get("ADAPTER_ANALYST_BUDGET"))
# AJ12 (test 20): the register rows the codes of the chat's documents point to (a fault
# code, a lot inside a lot range) go into its context (linked_records.py). Only "off"
# switches it off.
LINKED_RECORDS = (os.environ.get("ADAPTER_LINKED_RECORDS", "on") or "on").strip().lower() \
    != "off"
# R-M5: an Office chat question that needs every file (a list, a count, a total,
# what is missing) reads its files whole (full_review.py), within these limits.
FULL_REVIEW = full_review.settings()
# Analyst patterns, sequences and counts may treat same-named person records as one
# person (never when their records conflict). An identity rule the customer owns:
# only the explicit value turns it on; anything else keeps the records apart.
GRAPH_NAME_JOIN = (os.environ.get("ADAPTER_GRAPH_NAME_JOIN", "off") or "off").strip().lower() \
    == "same_name"


def _relation_list(name, default):
    raw = os.environ.get(name)
    raw = default if raw is None else raw
    if raw.strip().lower() == "off":
        return []
    return [r.strip() for r in raw.split(",") if r.strip()]


def _bounded_int(name, default, low, high):
    try:
        value = int(os.environ.get(name, "") or default)
    except ValueError:
        sys.stderr.write("[adapter] invalid %s -> %d\n" % (name, default))
        return default
    return max(low, min(value, high))


# The analyst investigation tool (graph /query/investigate): the person-to-person
# relations it follows and those that link people through a shared entity (an
# incident). Ids the active profile lacks are dropped; none left (or "off" for
# both) leaves the tool out of the plan.
INVESTIGATE_RELATIONS = _relation_list("ADAPTER_INVESTIGATE_RELATIONS", "RELATIVE_OF,CONTACT_OF")
INVESTIGATE_VIA = _relation_list("ADAPTER_INVESTIGATE_VIA", "INVOLVED_IN")
# The "through a shared contact" step (E28): from a person to the other holders of
# a phone, e-mail or address they hold, labelled as such -- never an identity.
# ask: when the message asks for it (default); always; off. Anything else: off.
INVESTIGATE_SHARED_CONTACT = orchestrator.shared_contact_mode(
    os.environ.get("ADAPTER_INVESTIGATE_SHARED_CONTACT"))
INVESTIGATE_BRANCH = _bounded_int("ADAPTER_INVESTIGATE_BRANCH", 50, 1, 50)
INVESTIGATE_MAX_ROWS = _bounded_int("ADAPTER_INVESTIGATE_MAX_ROWS", 500, 1, 500)
# The rows of one table given to the answer model as facts; the export, the
# diagram and the person summaries take every row.
INVESTIGATE_ANSWER_ROWS = _bounded_int("ADAPTER_INVESTIGATE_ANSWER_ROWS", 80, 1, 500)
# The identifier subtypes a source document states as its own number (a report's
# file number): shown beside the graph facts and investigation rows it backs.
# "off" shows none; an unknown subtype simply matches nothing.
DOCUMENT_REFS = _relation_list("ADAPTER_DOCUMENT_REFS", "case_number")
# Its spreadsheet export: column order and sheet layout (investigation_export.py).
INVESTIGATION_XLSX = investigation_export.settings()
# The organisation's templates (E18, templates.py): the DOCX frame of every
# generated Word file, the spreadsheet layout and the organisation card the
# model gets as background. Empty ADAPTER_TEMPLATES_DIR: the built-in look.
TEMPLATES = templates.TemplateStore.from_env()
# The template library (E32 S2, template_library.py): Word, Excel and PowerPoint
# templates for the tasks, per instance under ADAPTER_TEMPLATES_DIR/library.
TEMPLATE_LIBRARY = template_library.TemplateLibrary.from_env()
# The deck renderer (deck_render/, deck_render_client.py): the slide pictures of a
# task's deck before it is saved. Without ADAPTER_DECK_RENDER_URL: no previews.
DECK_RENDER = deck_render_client.DeckRenderer.from_env()
DECK_PREVIEW_WIDTH = 960
DECK_PREVIEW_CACHE = 6
_DECK_PREVIEWS = {}
_DECK_PREVIEW_LOCK = threading.Lock()


def library_rooms(scope_drives, access):
    """The rooms whose library templates a caller sees: None in the Office AI
    (every template, decision 12), else the scope's drive roots the ACL lets
    the caller see."""
    if _office_agent_on():
        return None
    if isinstance(access, dict):
        access = acl.Access.from_dict(access)
    if access is None:
        return []
    visible = _visible(access)
    rooms = []
    for raw in scope_drives or ():
        root = corpus.norm(str(raw or ""))
        if root and visible(root) and root not in rooms:
            rooms.append(root)
    return rooms


def library_template(template_id, scope_drives, access):
    """A library template for the task path (S4/S5/S6): (bytes,
    ooxml_guard.OoxmlPackage, entry), checked again now, if the caller of
    this scope may use it. `scope_drives` and `access` as a task request
    holds them (request["scope_drives"], request["access"]).
    template_library.LibraryError: not_found, not_visible, broken, a guard
    code, library_not_configured / library_unreadable."""
    return TEMPLATE_LIBRARY.fetch(template_id, library_rooms(scope_drives, access))


# The company profile (E12): effective facts up to the caller's clearance are
# the model's background, chosen per answer (_answer -> llm.organisation_for).
# ADAPTER_COMPANY_DIR: a folder the instances of one machine share (R-K7).
COMPANY = company_profile.CompanyProfile.from_env(TEMPLATES)
llm.ORGANISATION = lambda question, clearance: company_profile.prompt_block(
    COMPANY.facts(), question, clearance)


def _vat_table():
    """The machine's VAT rate table (vat.py, the company profile's), read afresh for each
    task; empty when unset or unreadable (the documents alone)."""
    return vat.RateTable.of(COMPANY.vat_rates())


def _company_logo():
    """The organisation's logo for the built-in look of a written file, or None.
    A logo that cannot be read never stops a file from being written."""
    try:
        return COMPANY.logo()
    except Exception as e:  # noqa: BLE001
        sys.stderr.write("[adapter] company logo not used: %s\n" % e)
        return None


def _company_slogan(lang):
    """The company profile's slogan in `lang` for the header of a written file, or "":
    none in that language, none shown. Public facts only, like the logo. A profile that
    cannot be read never stops a file from being written."""
    try:
        return company_profile.slogan(COMPANY.facts(), lang)
    except Exception as e:  # noqa: BLE001
        sys.stderr.write("[adapter] company slogan not used: %s\n" % e)
        return ""


def _take_over_card():
    """The organisation card of the first step becomes profile facts, once."""
    try:
        taken = COMPANY.take_over_card()
    except (OSError, company_profile.ProfileInvalid, templates.TemplateInvalid) as e:
        sys.stderr.write("[adapter] company profile: card not taken over: %s\n" % e)
        return
    if taken:
        sys.stderr.write("[adapter] company profile: %d facts taken over from the "
                         "organisation card\n" % taken)


def _clearance_of(access):
    """The ACL level index the company facts are given up to."""
    if access is None:
        return 0
    return access.clearance if access.enforced else len(acl.LEVELS) - 1


class _CompanyReader:
    """One reading of documents into profile proposals at a time, on the heavy
    slot (company_extract.py): every part of each document, read with the
    administrator's access."""

    def __init__(self):
        self._lock = threading.Lock()
        self._state = {"state": "idle"}
        self._cancel = threading.Event()
        self._job = None

    def status(self):
        with self._lock:
            return dict(self._state)

    def _update(self, **values):
        with self._lock:
            self._state.update(values)

    def start(self, paths, user, access, actor=None):
        with self._lock:
            if self._state.get("state") in ("queued", "running"):
                return False
            self._cancel = threading.Event()
            self._job = "company-" + uuid.uuid4().hex[:12]
            self._state = {"state": "queued", "user": user, "documents": len(paths),
                           "done": 0, "parts": 0, "proposals": 0, "failed": [],
                           "started_at": int(time.time())}
        threading.Thread(target=self._run, args=(paths, user, access, self._job, actor),
                         name="company-reader", daemon=True).start()
        return True

    def cancel(self):
        self._cancel.set()
        with self._lock:
            job, user = self._job, self._state.get("user")
        if job:
            HEAVY_SCHEDULER.cancel(job, user, "")

    def _read(self, path, user, access, cancel):
        res = rag_post_json("/rag/document_context",
                            {"corpus_id": corpus.corpus_id_of_path(path), "tenant_id": TENANT_ID,
                             "source_path": path, "max_context_tokens": ANALYZE_DOC_MAX_TOKENS,
                             "access": access.as_rag()})
        level = acl.level_name(ACL.effective(path, MIRROR.acl_of).classification)
        name = path.rsplit("/", 1)[-1]
        found = []
        for group in company_extract.parts(res.get("contexts") or []):
            if cancel():
                break
            content, _, _ = llm._chat(company_extract.system_prompt(),
                                      company_extract.user_prompt(name, group),
                                      timeout=company_extract.PART_TIMEOUT, stream=False,
                                      num_predict=company_extract.PART_PREDICT,
                                      response_format=company_extract.SCHEMA)
            found += company_extract.proposals(content, group, path, level)
            with self._lock:
                self._state["parts"] += 1
        return found

    def _run(self, paths, user, access, job, actor=None):
        try:
            with HEAVY_SCHEDULER.slot(job, user, "") as slot_cancel:
                self._update(state="running")

                def cancelled():
                    return self._cancel.is_set() or slot_cancel.is_set()

                for path in paths:
                    if cancelled():
                        break
                    try:
                        found = self._read(path, user, access, cancelled)
                        added = COMPANY.add_proposals(found, actor or user)
                    except Exception as e:  # noqa: BLE001 -- one document must not stop the rest
                        sys.stderr.write("[adapter] company reading of %s failed: %s\n"
                                         % (path, e))
                        with self._lock:
                            self._state["failed"].append(path)
                        added = 0
                    with self._lock:
                        self._state["done"] += 1
                        self._state["proposals"] += added
                self._update(state="cancelled" if cancelled() else "done",
                             finished_at=int(time.time()))
        except scheduler.QueueCancelled:
            self._update(state="cancelled", finished_at=int(time.time()))
        except Exception as e:  # noqa: BLE001
            sys.stderr.write("[adapter] company reading failed: %s\n" % e)
            self._update(state="failed", error=str(e)[:200], finished_at=int(time.time()))


COMPANY_READER = _CompanyReader()
# The company tab lists at most this many matching files; a search narrows it.
MAX_PICKABLE_DOCUMENTS = 300
_LANG_NAMES = {code: name for name, code in orchestrator.LANG_CODES.items()}


# Purpose-bound queries (concept 5.2) and their log (5.3): see purpose.py and
# querylog.py. Off by default; required on a box that serves case work.
PURPOSE = purpose.settings()
QUERY_LOG = querylog.QueryLog.from_env()


def _purpose():
    """PURPOSE with this app's company-profile choice applied (AB8; the case-number
    mode, and the form of a case number its numbering template gives)."""
    config = purpose.effective(PURPOSE, COMPANY.case_ref_choice())
    numbering = _case_numbering()
    if numbering is None:
        return config
    register = _case_register()
    app = COMPANY.app_key
    known = (lambda ref: register.known(ref, app)) if register is not None else None
    return purpose.with_numbering(config, numbering, known,
                                  numbering.render(numbering.start, _case_day()))


# Case numbers (casenum.py): the app's template in the company profile, the
# counter and the register next to it.
def _case_numbering():
    """This app's casenum.Numbering, or None (none set, or no company folder)."""
    if not COMPANY.configured:
        return None
    return casenum.stored_numbering(COMPANY.case_numbering())


def _case_register():
    folder = COMPANY.folder
    return casenum.register(folder) if folder else None


def _case_day():
    """Today in the box's zone: the year and month of a case number."""
    return datetime.datetime.now(BOX_TZ).date()


def case_ref_for_run(user, policy, previous=None):
    """The case number of one scheduled run of `user` (HTTP-free, for the
    scheduler): policy "same" keeps `previous` (a new one when there is none),
    "new" issues a new one each run (casenum.case_ref_for_run). The caller
    puts it into the run's request `purpose` like a typed one. Raises
    casenum.CaseNumberError (numbering_off, exhausted, unavailable), OSError
    when the register cannot be written, ValueError for an unknown policy."""
    return casenum.case_ref_for_run(COMPANY.folder, _case_numbering(), COMPANY.app_key, user,
                                    policy, previous, _case_day())


def _case_on_thread(user, req_scope, profile, conversation_id, thread_scope, bound):
    """A chat thread keeps the case number its latest request named."""
    if not (bound or {}).get("case_ref"):
        return
    SESSIONS.set_case_ref(user, thread_scope or chat_policy.history_scope(
        req_scope.session_scope, profile), conversation_id, bound["case_ref"])


def _case_file_name(name, bound):
    """`<case number> <name>`: a saved file names the case it belongs to ('/'
    and other characters a file name cannot hold become '-')."""
    case_ref = str((bound or {}).get("case_ref") or "").strip()
    if not case_ref or not name:
        return name
    safe = re.sub(r"[\\/:*?\"<>|\x00-\x1f]+", "-", case_ref).strip(" .-")
    if not safe or name.startswith(safe):
        return name
    candidate = "%s %s" % (safe, name)
    try:
        return drivestore.check_segment(candidate)
    except drivestore.StoreError:
        return name


def app_settings():
    analyst = APP_MODE == APP_ANALYST
    return {"mode": APP_MODE, "drive_browser": not analyst, "quick_actions": not analyst,
            "orchestrator": analyst and GRAPH.enabled, "purpose": purpose.public(_purpose()),
            # E33: relationship analysis exists here (GRAPH_URL); the UI hides its
            # view and the questions that need it otherwise.
            "graph": GRAPH.enabled,
            "watchlist": analyst and GRAPH.enabled and WATCHLIST,
            "office_agent": _office_agent_on(),
            "default_language": UI_LANGUAGE or None}


def _answer_summary(result):
    """What the query log keeps of an answer: never its text."""
    citations = result.get("citations") or []
    return {"ok": bool(result.get("ok")), "audit_id": result.get("audit_id"),
            "citations": len(citations), "sources": querylog.sources_of(citations),
            "graph_calls": [c.get("tool") for c in (result.get("graph") or {}).get("calls") or []],
            "full_reading": bool(result.get("deep")), "clarify": bool(result.get("clarify")),
            "sampling": result.get("sampling"),
            "output_guard": result.get("output_guard"),
            "error": result.get("error")}


def _output_guard(backend):
    """AK9: what the instruction-echo guard did to an answer, from its backend label:
    "instructions_withheld", "instructions_asked_again" or None."""
    backend = backend or ""
    if prompt_echo.WITHHELD_LABEL in backend:
        return "instructions_withheld"
    if prompt_echo.RETRIED_LABEL in backend:
        return "instructions_asked_again"
    return None


def _log_query(user, drive, req_scope, kind, bound, question, result, access=None):
    """Record one bound query (purpose on). False only when the log is required
    and could not be written -- the caller then withholds the answer."""
    mode = _purpose()["mode"]
    if mode == "off":
        return True
    entry = {"user": user, "drive": corpus.norm(drive),
             "drives": list(req_scope.drive_roots) if req_scope is not None else [],
             "kind": kind, "case_ref": bound.get("case_ref"),
             "legal_basis": bound.get("legal_basis"), "question": question, "result": result}
    if _protected_entry(access, result):
        entry["protected"] = True
    try:
        QUERY_LOG.record(entry)
        return True
    except OSError as e:
        sys.stderr.write("[adapter] query log: %s\n" % e)
        return mode != "required"


def _protected_path(path):
    """The protected part of an imported record (E29: an informant)."""
    return isinstance(path, str) and "/~records/" in path and "/~protected/" in path


def _protected_member(access):
    """E29: is the caller a member of the profile's protected_principals? None when
    the profile cannot be read now (the graph is away)."""
    if not GRAPH.enabled:
        return False
    try:
        prof = orchestrator.profile(GRAPH)
    except graph.GraphError:
        return None
    return orchestrator.protected_member(prof, access.as_rag() if access is not None else None)


def _protected_entry(access, result):
    """A query log record others may see only without its question and sources:
    a protected member's (the question may name an informant), or one that read a
    protected record. Undecidable membership counts as protected."""
    sources = (result or {}).get("sources") if isinstance(result, dict) else None
    if any(_protected_path(p) for p in sources or ()):
        return True
    return _protected_member(access) is not False

# Multi-turn conversation memory (spec sec 2.4 + ViVeSecBox team: keep the
# user's conversation, spill to disk on inactivity, reload on return).
SESSIONS = session.SessionManager.from_env()
# The active drive a user picked when the ViVeSecBox named none (R-K5).
DRIVE_CHOICES = drive_choice.DriveChoices.from_env()
# The user's last "Search in" choice (R-K5, R-A2): kept on the box, per user.
SCOPE_CHOICES = drive_choice.ScopeChoices.from_env()
# The user's own profile (F1): background for the model, written by the user.
USER_PROFILES = user_profile.UserProfiles.from_env()
# Watchlist pilot (watch.py): off unless ADAPTER_WATCHLIST=on.
WATCHLIST = watch.enabled_from_env()
WATCHES = watch.WatchStore.from_env()

# AIBox->ViVeSecBox file-save channel (aibox_more3 §1): the box connects to
# GET /api/v1/ws/fs while fs_ready; generated files are session-stored FIRST
# (FILES), then transferred over the channel with put-file (retry on
# 'temporary', keep + download fallback on 'permission'/no channel).
FILES = filestore.FileStore(
    (os.environ.get("ADAPTER_FILES_DIR", "/data/generated") or "").strip() or None)
WSFS = wsfs.FsChannelHub()
# AI13: the readable name of a user id, and the folder name of a user's outputs.
PEOPLE = people.People.from_env()

# Answer-rating capture (customer pilot testing): POST /api/v1/ui/feedback
# appends the rating joined with the server-side answer trace to JSONL under
# ADAPTER_FEEDBACK_DIR. Rated exchanges are the seed of a per-customer gold set.
FEEDBACK = feedback.FeedbackStore.from_env()
TRACES = feedback.TraceRegistry(
    cap=int(os.environ.get("ADAPTER_FEEDBACK_TRACES", "200") or 200))
PUTFILE_RETRIES = int(os.environ.get("ADAPTER_PUTFILE_RETRIES", "3") or 3)
PUTFILE_RETRY_DELAY = float(os.environ.get("ADAPTER_PUTFILE_RETRY_DELAY", "1.0") or 1.0)
PUTFILE_TIMEOUT = float(os.environ.get("ADAPTER_PUTFILE_TIMEOUT", "30") or 30)
GETFILE_TIMEOUT = float(os.environ.get("ADAPTER_GETFILE_TIMEOUT", "60") or 60)
FILES_DOWNLOAD_PATH = "/api/v1/ui/files/download"
DRIVE_FILE_PATH = "/api/v1/ui/file"

# The box's own file store (E27 S5, standalone mode only): uploads wait in
# quarantine until clamd has scanned them, then the upload worker moves them
# into the room and indexes them on the sync's own RAG path (_store_index).
# On a paired box (P3) the store holds only the box's own rooms under
# ADAPTER_LOCAL_PREFIX; without that prefix there is no store there.
STORE = drivestore.DriveStore.from_env(
    prefix=None if INTEGRATION == integration.MODE_STANDALONE else corpus.LOCAL_PREFIX or None)
if INTEGRATION != integration.MODE_STANDALONE and not corpus.LOCAL_PREFIX:
    STORE.root = None
# Update approval (E07): state and requests of the host updater, nothing is installed here.
UPDATES = updates.UpdateChannel.from_env()
# Virus definitions (Y1 clamav_defs.py): uploads and requests for the host, nothing is installed here.
CLAMAV_DEFS = clamav_defs.DefsChannel.from_env()
# Shutting the machine down (E70): state and requests of the host side, nothing is done here.
POWER = box_power.PowerChannel.from_env()
STORE_WRITERS = drivestore.parse_writers(os.environ.get("ADAPTER_STORE_WRITERS"))
UPLOAD_SCAN = drivestore.parse_scan_mode(os.environ.get("ADAPTER_UPLOAD_SCAN"))
CLAMD = clamd.Clamd.from_env()
STORE_PREFIX = "/api/v1/ui/store/"
VIDEOS = video_store.VideoLibrary.from_env()
VIDEOS.bind(lambda: STORE, lambda: STORAGE.is_locked() or _PRESENCE_LOST[0])
# Bodies of refused uploads up to this size are read and dropped, so the client
# sees the answer; a larger one is answered at once and the connection closed.
_DRAIN_LIMIT = 1024 * 1024


def _store_index_dir(path):
    rag_post_json("/index/upsert/directory",
                  {"corpus_id": corpus.corpus_id_of_path(path), "tenant_id": TENANT_ID,
                   "path": path, "metadata": {"file": False}, "acl": _flat_acl(path)})
    MIRROR.upsert(path, file=False, mtime=None, size=None)


def _store_folder_indexed(folder):
    """True when `folder` is a folder of the box's own store, indexed now if
    the mirror lacks it (with the folders above it): a room made on disk that
    never got a file of its own is not in the mirror, yet it is a valid import
    target (test 7, B3). Raises while the index cannot be reached."""
    if not STORE.enabled:
        return False
    try:
        if STORE.kind(folder) != "folder":
            return False
    except drivestore.StoreError:
        return False
    root = corpus.drive_root_of_path(folder)
    if root is None:
        return False
    chain = [root]
    for part in folder[len(root) + 1:].split("/") if folder != root else []:
        chain.append(chain[-1] + "/" + part)
    for path in chain:
        if MIRROR.get(path) is None:
            _store_index_dir(path)
    return True


def _store_index(path):
    """Index one stored file the way the ViVeSecBox sync does: its folders,
    then file/check, then the content, then the graph. Raises while the index
    cannot be reached; the upload worker retries."""
    if STORAGE.is_locked() or _PRESENCE_LOST[0]:
        raise RuntimeError("storage locked")
    if _store_video(path):
        VIDEOS.register(path, STORE)
        return {"status": drivestore.STORED, "reason": "video"}
    root = corpus.drive_root_of_path(path)
    folders = [root]
    for part in path[len(root) + 1:].split("/")[:-1]:
        folders.append(folders[-1] + "/" + part)
    for folder in folders:
        if MIRROR.get(folder) is None:
            _store_index_dir(folder)
    info = STORE.stat_file(path)
    data = STORE.read_bytes(path)
    if info is None or data is None:
        raise RuntimeError("stored file missing")
    size, mtime = info
    return _index_content(path, data, size, mtime)


def _index_content(path, data, size, mtime):
    """The sync's file/check and content steps for bytes the box holds or has
    fetched, then the graph; the same path a ViVeSecBox sync takes."""
    corpus_id = corpus.corpus_id_of_path(path)
    if _own_output(path) and not _own_outputs_indexed():
        # AH6: listed and readable as before, but neither searched nor in the
        # graph; a copy indexed before is dropped from both.
        rag_post_json("/index/drop/tree", {"corpus_id": corpus_id, "tenant_id": TENANT_ID,
                                           "path": path, "keep_exact": False})
        MIRROR.upsert(path, file=True, mtime=mtime, size=size)
        GRAPH_FORWARD.drop_tree(path, corpus_id, False)
        return {"status": drivestore.STORED, "reason": OWN_OUTPUT_REASON}
    head = base64.b64encode(data[:256]).decode("ascii")
    flat = _flat_acl(path)
    res = rag_post_json("/index/upsert/file/check",
                        {"corpus_id": corpus_id, "tenant_id": TENANT_ID, "path": path,
                         "size": size, "mtime": mtime,
                         "content_type": resolve_content_type(path, head, None),
                         "head": head, "acl": flat})
    MIRROR.upsert(path, file=True, mtime=mtime, size=size)
    token = res.get("token")
    if not token:
        return {"status": drivestore.STORED, "reason": res.get("reason") or "not_indexed"}
    rag_started = time.perf_counter()
    try:
        out = rag_post_raw("/index/upsert/file/content/" + token, data)
    except Exception as exc:
        setattr(exc, "reindex_metrics", {
            "rag_seconds": time.perf_counter() - rag_started})
        raise
    rag_seconds = time.perf_counter() - rag_started
    rag_timings = out.get("timings") or {}
    out["reindex_metrics"] = {
        "rag_seconds": rag_seconds,
        "extraction_seconds": rag_timings.get("extraction_seconds") or 0.0,
        "embedding_seconds": rag_timings.get("embedding_seconds") or 0.0,
        "chunks": out.get("chunks") or 0,
        "embed_calls": out.get("embed_calls") or 0,
    }
    if _flat_acl(path) != flat:
        _acl_changed(path)
    if out.get("doc_id"):
        GRAPH_FORWARD.file(path, corpus_id, out["doc_id"], data)
        _doc_questions_touch(path)
    return {"status": drivestore.INDEXED, "chunks": out.get("chunks"),
            "reindex_metrics": out.get("reindex_metrics")}


def _store_unindex(path):
    """Remove a path and everything below it from the index, the mirror and
    the graph -- in that order, like the sync's drop/tree."""
    corpus_id = corpus.corpus_id_of_path(path)
    res = rag_post_json("/index/drop/tree", {"corpus_id": corpus_id, "tenant_id": TENANT_ID,
                                             "path": path, "keep_exact": False})
    MIRROR.drop_tree(path, False)
    GRAPH_FORWARD.drop_tree(path, corpus_id, False)
    _doc_questions_touch(path)
    if VIDEOS.enabled and _store_holds(path):
        try:
            VIDEOS.remove(path)
        except (OSError, ValueError):
            print("[adapter] video register cleanup deferred", file=sys.stderr)
    return res


UPLOADS = drivestore.UploadWorker(STORE, CLAMD, UPLOAD_SCAN, _store_index, _store_unindex)
# Rooms the box starts with (the installer: the rooms new tunnel users get), each created once.
DEFAULT_ROOMS = drivestore.parse_default_rooms(os.environ.get("ADAPTER_DEFAULT_ROOMS"), STORE.prefix)
DEFAULT_ROOMS_RETRY = 30.0


def _ensure_default_rooms(sleep=time.sleep):
    """Create the default rooms once the store is usable (a locked volume is
    mounted later), then index them; a room the index missed is indexed by
    its first upload or import."""
    while True:
        if not (STORAGE.is_locked() or _PRESENCE_LOST[0]):
            try:
                created = STORE.ensure_default_rooms(
                    DEFAULT_ROOMS,
                    known=lambda root: MIRROR.get(root) is not None or bool(MIRROR.paths_under(root)))
                break
            except (drivestore.StoreError, OSError) as e:
                sys.stderr.write("[adapter] default rooms not created yet: %s\n" % e)
        sleep(DEFAULT_ROOMS_RETRY)
    for root in created:
        sys.stderr.write("[adapter] default room %s created\n" % root)
        STORE.event("room_create", "system", root)
        try:
            _store_index_dir(root)
        except Exception as e:  # noqa: BLE001 - the first upload indexes the folder again
            sys.stderr.write("[adapter] room %s not indexed yet: %s\n" % (root, e))
    return created
# A store writer sends unreadable stored documents through extraction again (E10b).


def _reread_index(path):
    """Index a stored file again. A delete that ran meanwhile wins: what this
    put back into the index is removed again (as UploadWorker does)."""
    if STORE.kind(path) != "file":
        return {"status": "gone"}
    res = _store_index(path)
    if STORE.kind(path) != "file":
        _store_unindex(path)
        return {"status": "gone"}
    return res


REREAD = reread.Rereader(_reread_index)
REREAD_MAX_PATHS = 500


def _rereadable():
    """Stored files can be read again only where the box holds them."""
    return STORE.enabled


def _store_holds(path):
    """Whether the box's own store holds `path`: every room of a standalone
    box, only the local rooms of a paired one."""
    if not STORE.enabled:
        return False
    return INTEGRATION == integration.MODE_STANDALONE or corpus.is_local(path)


def _store_video(path):
    return (VIDEOS.enabled and drivestore.extension_of(path) in video_store.EXTENSIONS
            and _store_holds(path))


def _store_scanning(path):
    """Whether `path` is not in the store yet but an upload to it is still on its
    way (quarantine, scan, indexing): a file saved a moment ago."""
    if not _store_holds(path):
        return False
    try:
        return STORE.kind(path) is None and bool(STORE.pending_for(path))
    except drivestore.StoreError:
        return False


# Reindexing a drive on an administrator's request (AG8, reindex.py): the drive's
# files go through the sync's own index path again, one drive at a time, in a
# heavy slot of the scheduler.
REINDEX = reindex.Runs()
REINDEX_USER = "~reindex"


def _box_index(path, box_user):
    """Index one file of a ViVeSecBox drive again: fetched over ws-fs as
    `box_user` (the box applies its own access rules), then the sync's check
    and content steps. A file the box says it no longer has is dropped."""
    if STORAGE.is_locked() or _PRESENCE_LOST[0]:
        raise reindex.Abort("storage_locked")
    meta = MIRROR.get(path)
    if meta is None or not meta.get("file"):
        return {"status": "gone"}
    fetch_started = time.perf_counter()
    try:
        header, data = WSFS.get_file(box_user, path, timeout=GETFILE_TIMEOUT)
    except wsfs.ChannelError:
        raise reindex.Abort("no_channel", {
            "fetch_seconds": time.perf_counter() - fetch_started})
    fetch_seconds = time.perf_counter() - fetch_started
    error = (header or {}).get("error")
    if error in ("not-found", "missing"):
        _store_unindex(path)
        return {"status": "gone", "reindex_metrics": {"fetch_seconds": fetch_seconds}}
    if error:
        exc = RuntimeError(str(error))
        exc.reindex_metrics = {"fetch_seconds": fetch_seconds}
        raise exc
    if not data:
        exc = RuntimeError("the box returned no file content")
        exc.reindex_metrics = {"fetch_seconds": fetch_seconds}
        raise exc
    size = meta.get("size")
    try:
        result = _index_content(path, data, len(data) if size is None else size,
                                meta.get("mtime"))
    except Exception as exc:
        metrics = getattr(exc, "reindex_metrics", {})
        exc.reindex_metrics = dict(metrics, fetch_seconds=fetch_seconds)
        raise
    metrics = dict(result.get("reindex_metrics") or {}, fetch_seconds=fetch_seconds)
    result["reindex_metrics"] = metrics
    return result


def _reindex_plan(drive):
    """[(action, path)] for one drive. The box's own rooms: every stored file is
    indexed again and what the index holds but the disk no longer does is
    dropped. A ViVeSecBox drive: every file the box announced; the box answers
    for the ones it no longer has."""
    files = sorted(p for p in MIRROR.paths_under(drive) if (MIRROR.get(p) or {}).get("file"))
    if not _store_holds(drive):
        return [(reindex.INDEX, p) for p in files]
    stored = sorted(p for p in STORE.walk(drive) if STORE.kind(p) == "file")
    held = set(stored)
    return ([(reindex.INDEX, p) for p in stored]
            + [(reindex.DROP, p) for p in files if p not in held])


def _reindex_drop(path):
    """Drop a file the disk lacked when the plan was made, unless it arrived since."""
    if STORE.kind(path) == "file" or _store_scanning(path):
        return
    _store_unindex(path)


def _store_reindex_file(path):
    if STORAGE.is_locked() or _PRESENCE_LOST[0]:
        raise reindex.Abort("storage_locked")
    return _store_index(path)


def _reindex_worker(drive, box_user, user, cancel_event=None):
    index = _store_reindex_file if _store_holds(drive) else (lambda path: _box_index(path, box_user))
    with gpu_gate.work_class("background"):
        reindex.run(REINDEX, drive, _reindex_plan, index, _reindex_drop, cancel_event)
    state = REINDEX.get(drive) or {}
    STORE.event("reindex_" + str(state.get("status")), user, drive,
                **{key: state.get(key) for key in ("total", "processed", "indexed", "skipped",
                                                   "removed", "failed", "error")},
                summary=state.get("metrics"))


# The viewer's simplified preview of office documents (/ui/file/preview): what the
# RAG's extractor reads as tables and text and a browser cannot show by itself.
PREVIEW_EXTENSIONS = frozenset((
    ".xlsx", ".xlsm", ".xls", ".ods", ".csv", ".tsv",
    ".docx", ".odt", ".rtf", ".pptx", ".ppt", ".odp",
))
PREVIEW_MAX_ROWS = 5000            # shared by the document's tables
PREVIEW_MAX_TEXT_CHARS = 300000


def _preview_of(document):
    """The reply of /ui/file/preview from an extracted document: its text and
    tables (with the source row numbers), within the preview's limits."""
    text = str(document.get("text") or "")
    truncated = bool(document.get("truncated"))
    if len(text) > PREVIEW_MAX_TEXT_CHARS:
        text, truncated = text[:PREVIEW_MAX_TEXT_CHARS], True
    tables = []
    stem = os.path.splitext(str(document.get("file") or ""))[0]
    for table in document.get("tables") or []:
        if not isinstance(table, dict):
            continue
        rows = table.get("rows") or []
        label = str(table.get("name") or "")
        # The extractor names a table "<file stem> <sheet>": the tab shows the sheet.
        if stem and label.startswith(stem + " "):
            label = label[len(stem) + 1:]
        tables.append({"name": label,
                       "header": list(table.get("header") or []),
                       "rows": rows,
                       "row_numbers": list(table.get("row_numbers") or []),
                       "rows_total": table.get("rows_total", len(rows)),
                       "truncated": bool(table.get("truncated"))})
    return {"ok": True, "file": document.get("file"), "format": document.get("format"),
            "text": text, "tables": tables, "truncated": truncated}

# Administration of a standalone box (E27 S7): only callers whose verified
# token carries the admin role (the authentication service's ADMIN_ROLE).
ADMIN_PRINCIPAL = "role:admin"
_ACL_RULES_LOCK = threading.Lock()


def _clamav_max_age_days(raw):
    """Virus definitions older than this are flagged on the admin page."""
    value = (raw or "").strip()
    if not value:
        return 7
    try:
        days = int(value)
    except ValueError:
        days = 0
    if not 1 <= days <= 365:
        sys.stderr.write("[adapter] ADAPTER_CLAMAV_MAX_AGE_DAYS=%r is not 1..365 -> 7\n" % raw)
        return 7
    return days


CLAMAV_MAX_AGE_DAYS = _clamav_max_age_days(os.environ.get("ADAPTER_CLAMAV_MAX_AGE_DAYS"))


def _acl_resync_now():
    """Push a rules change to the RAG at once instead of at the next loop
    pass; the loop retries when this fails."""
    try:
        _acl_resync()
    except Exception as e:  # noqa: BLE001
        sys.stderr.write("[adapter] acl resync after a rules change failed: %s\n" % e)


def _upload_view(record):
    """What the uploader sees of one upload record. A record of an own output
    that an earlier version indexed (its status is kept on disk) reads as
    stored, not a source: the start-up sweep has dropped it from the index."""
    view = {key: record.get(key) for key in (
        "id", "path", "size", "sha256", "status", "scan", "signature", "reason",
        "chunks", "created", "updated")}
    if (view["status"] in (drivestore.INDEXED, drivestore.INDEX_PENDING, drivestore.INDEXING)
            and not _own_outputs_indexed() and _own_output(view["path"] or "")):
        view.update(status=drivestore.STORED, reason=OWN_OUTPUT_REASON, chunks=None)
    return view


def _content_disposition(disposition, name):
    """A header value every client reads, for any file name: an ASCII fallback
    plus the exact UTF-8 name (RFC 6266/5987)."""
    fallback = "".join(ch if 32 <= ord(ch) < 127 and ch not in '"\\' else "_" for ch in name)
    return "%s; filename=\"%s\"; filename*=UTF-8''%s" % (
        disposition, fallback or "document", urllib.parse.quote(name, safe=""))

# Types the document viewer may render INLINE. Anything else is sent as an
# attachment: an inline .html or .svg would execute in the UI's own origin.
_INLINE_TYPES = {
    "pdf": "application/pdf",
    "txt": "text/plain; charset=utf-8",
    "md": "text/plain; charset=utf-8",
    "markdown": "text/plain; charset=utf-8",
    "csv": "text/plain; charset=utf-8",
    "tsv": "text/plain; charset=utf-8",
    "log": "text/plain; charset=utf-8",
    "json": "text/plain; charset=utf-8",
    "yaml": "text/plain; charset=utf-8",
    "yml": "text/plain; charset=utf-8",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
}

# Async UI query channel (spec sec 2.4: the answer takes time, so /ui/ask
# submits a job and /ui/poll long-polls for it). Long-poll waits are bounded so
# proxies/tunnels do not time out; finished-but-unpolled jobs are reaped.
LONGPOLL_SECONDS = float(os.environ.get("ADAPTER_LONGPOLL_SECONDS", "25") or 25)
LONGPOLL_MAX = float(os.environ.get("ADAPTER_LONGPOLL_MAX", "55") or 55)
# An answer that took this long is marked in the request log (a long poll's wait
# is not): the ViVeSecBox frame socket may give up on a slow one (AK26).
SLOW_REQUEST_S = 5.0
JOBS = jobstore.JobStore.from_env(interrupt_cause=POWER.interrupt_cause)
JOB_QUEUE_MAX = int(os.environ.get("ADAPTER_JOB_QUEUE_MAX", "5") or 5)
# Heavy jobs (and office tasks, in their own queue) running at once; each model call
# of theirs is still a "task" call of the machine's GPU gate, which bounds them.
HEAVY_WORKERS = _bounded_int("ADAPTER_HEAVY_WORKERS", 1, 1, 8)
# 36/4 (M1-4): the generation model is loaded when the UI opens or a question comes in
# and the model server has unloaded it, not by the first answer call.
WARMUP = model_warmup.Warmup(llm.OLLAMA_URL, llm.GEN_MODEL, llm.NUM_CTX,
                             enabled=model_warmup.enabled_from_env(),
                             available=lambda: llm.GENERATE != "off", api=llm.LLM_API)
# E10a: the parts of a whole-document analysis read so far, so that one that
# stopped before its end continues where it stopped.
ANALYSIS_CHECKPOINTS = analysis_checkpoint.CheckpointStore.from_env()


def shutdown_block():
    """The shutdown or restart under way (E70), as the UI's header and refusals
    need it: {phase, action}, or None. Nothing about who asked for it."""
    if not POWER.draining():
        return None
    state = POWER.state()
    return {"phase": state["phase"], "action": state["action"]}


def status_payload(trusted=True, presence=True):
    """Build the ViVeSecBox readiness/status response.

    The corpus-wide counters (index, mirror) describe documents a given user
    may not see, so they are only included for the trusted channel (mTLS or a
    process on the box). A user's view of the box is /api/v1/ui/insight.
    `presence` is False for the UI's own probe (/api/v1/ui/status), which must
    never count as the ViVeSecBox's poll.

    ui-ready : the box may forward user queries (adapter up + RAG reachable +
               storage unlocked).
    fs-ready : the box may start index sync (storage unlocked / mounted).
    features : licensed agent types ('basic' always present).
    """
    if presence:
        _LAST_STATUS_TS[0] = time.time()
        # An authenticated status poll re-establishes presence and arms the watchdog
        # (but a poll never clears a presence-lock once tripped -- only unlock does).
        if WATCHDOG_ENFORCES and not _PRESENCE_LOST[0]:
            _WD_ARMED[0] = True
    index = {}
    rag_ok = False
    rag_build = None
    try:
        stats = rag_get("/stats")
        index = stats.get("stats", {})
        rag_build = stats.get("version")
        rag_ok = True
    except Exception:  # noqa: BLE001
        index = {"error": "rag unavailable"}
    locked = STORAGE.is_locked() or _PRESENCE_LOST[0]
    fs_ready = not locked
    ui_ready = rag_ok and not locked
    # aibox_more3 §2: the canonical keys are snake_case (ui_ready/fs_ready)
    # plus storage_locked; the legacy dash keys are kept for one transition
    # release so older ViVeSecBox builds / the demo UI do not break.
    return {"ok": True,
            "integration": INTEGRATION,
            "ui_ready": ui_ready, "fs_ready": fs_ready,
            "storage_locked": locked,
            "ui-ready": ui_ready, "fs-ready": fs_ready,  # legacy (transition)
            "features": FEATURES, "locked": locked,
            "presence_lost": _PRESENCE_LOST[0],
            "watchdog_seconds": WATCHDOG_SECONDS,
            "storage": STORAGE.status(),
            "sessions": SESSIONS.stats(),
            "scope": {"header": scope.HEADER_OTHER_DRIVES,
                      "entitlements": ENTITLEMENTS is not None,
                      "all_drives": SCOPE_ALL_DRIVES,
                      "box_probe": SCOPE_BOX_PROBE},
            "ws_fs": {"connected": WSFS.connected()},
            "files": FILES.stats(),
            "voice": voice.status(),
            "chat_policy": chat_policy.settings(),
            "app": app_settings(),
            "identity": identity_settings(),
            "version": version_block(rag_build),
            "paired": PROVISIONER.is_initialized(),
            "shutdown": shutdown_block(),
            "acl": ACL.settings(),
            **({"mirror": MIRROR.stats(), "index": index} if trusted else {})}


_BUILD_FIELDS = ("version", "commit", "dirty", "tagged", "label", "built_at")


def _public_build(info):
    if not isinstance(info, dict):
        return None
    return {key: info.get(key) for key in _BUILD_FIELDS}


def version_block(rag_build):
    """Release identity of the box (E01): one calendar version and one source
    commit expected across adapter and RAG. `consistent` is False whenever the
    RAG is unreachable or runs a different build than the adapter, which is how
    a partial redeploy shows up."""
    adapter = _public_build(build_info.BUILD)
    rag = _public_build(rag_build)
    consistent = bool(rag and adapter["version"] and rag["version"] == adapter["version"]
                     and rag["commit"] == adapter["commit"])
    return {"release": adapter["label"], "version": adapter["version"],
            "commit": adapter["commit"], "consistent": consistent,
            "ui_version": UI_VERSION,
            "components": {"adapter": adapter, "rag": rag}}


def version_payload():
    """Read-only release and pairing summary for fleet overviews. Unlike
    status_payload it never counts as a ViVeSecBox presence poll, so polling it
    cannot keep the presence watchdog from locking the storage."""
    rag_build = None
    try:
        rag_build = rag_get("/health", timeout=5).get("version")
    except Exception:  # noqa: BLE001
        pass
    return {"ok": True, "version": version_block(rag_build),
            "integration": INTEGRATION,
            "paired": PROVISIONER.is_initialized(),
            "ws_fs": {"connected": WSFS.connected()},
            "storage_locked": STORAGE.is_locked() or _PRESENCE_LOST[0]}


def _watchdog_loop():
    """Presence-based lock: if no authenticated status poll arrives within
    WATCHDOG_SECONDS, the ViVeSecBox is assumed gone -> lock the storage and
    stop serving agentic queries (spec sec 2.2)."""
    interval = max(2, min(15, (WATCHDOG_SECONDS // 3) or 2))
    while True:
        time.sleep(interval)
        if not WATCHDOG_ENFORCES or not _WD_ARMED[0] or _PRESENCE_LOST[0]:
            continue
        if time.time() - _LAST_STATUS_TS[0] > WATCHDOG_SECONDS:
            _PRESENCE_LOST[0] = True
            _WD_ARMED[0] = False
            try:
                STORAGE.lock()
            except Exception as e:  # noqa: BLE001
                sys.stderr.write("[adapter] watchdog lock failed: %s\n" % e)
            # Stop serving agentic queries AND evict in-memory conversations:
            # the ViVeSecBox is gone, so no cleartext-derived context should
            # linger in RAM (disk spill survives for a clean reload on unlock).
            try:
                SESSIONS.flush_memory()
            except Exception as e:  # noqa: BLE001
                sys.stderr.write("[adapter] watchdog session flush failed: %s\n" % e)
            sys.stderr.write("[adapter] presence lost (%ds without status) -> "
                             "storage locked\n" % WATCHDOG_SECONDS)


def factory_reset_action():
    """Wipe the box back to factory state (J6 physical reset pin, spec sec 1):
    de-provision the mTLS PKI, clear the metadata mirror, drop all conversation
    memory + disk spill, lock the storage, and clear the RAG index. After this
    the ViVeSecBox can re-run init/prepare -> commit from scratch."""
    sys.stderr.write("[adapter] FACTORY RESET triggered (physical pin)\n")
    try:
        n = PROVISIONER.reset()
        sys.stderr.write("[adapter] factory reset: removed %d PKI files\n" % n)
    except Exception as e:  # noqa: BLE001
        sys.stderr.write("[adapter] factory reset PKI wipe failed: %s\n" % e)
    try:
        MIRROR.clear()
    except Exception as e:  # noqa: BLE001
        sys.stderr.write("[adapter] factory reset mirror clear failed: %s\n" % e)
    try:
        SESSIONS.purge()
    except Exception as e:  # noqa: BLE001
        sys.stderr.write("[adapter] factory reset session purge failed: %s\n" % e)
    try:
        DRIVE_CHOICES.purge()
    except Exception as e:  # noqa: BLE001
        sys.stderr.write("[adapter] factory reset drive choice purge failed: %s\n" % e)
    try:
        SCOPE_CHOICES.purge()
    except Exception as e:  # noqa: BLE001
        sys.stderr.write("[adapter] factory reset scope choice purge failed: %s\n" % e)
    try:
        USER_PROFILES.purge()
    except Exception as e:  # noqa: BLE001
        sys.stderr.write("[adapter] factory reset user profile purge failed: %s\n" % e)
    try:
        DOC_QUESTIONS.purge()
    except Exception as e:  # noqa: BLE001
        sys.stderr.write("[adapter] factory reset doc question purge failed: %s\n" % e)
    try:
        JOBS.purge()
    except Exception as e:  # noqa: BLE001
        sys.stderr.write("[adapter] factory reset job purge failed: %s\n" % e)
    try:
        n = FILES.purge()
        sys.stderr.write("[adapter] factory reset: removed %d generated files\n" % n)
    except Exception as e:  # noqa: BLE001
        sys.stderr.write("[adapter] factory reset file purge failed: %s\n" % e)
    try:
        n = STORE.purge()
        sys.stderr.write("[adapter] factory reset: removed %d stored files\n" % n)
    except Exception as e:  # noqa: BLE001
        sys.stderr.write("[adapter] factory reset store purge failed: %s\n" % e)
    try:
        LIFECYCLE.purge()
    except Exception as e:  # noqa: BLE001
        sys.stderr.write("[adapter] factory reset lifecycle purge failed: %s\n" % e)
    try:
        rag_post_json("/index/rebuild", {"clear": True})
    except Exception as e:  # noqa: BLE001
        sys.stderr.write("[adapter] factory reset RAG clear failed: %s\n" % e)
    try:
        STORAGE.lock()
    except Exception as e:  # noqa: BLE001
        sys.stderr.write("[adapter] factory reset storage lock failed: %s\n" % e)
    _PRESENCE_LOST[0] = True
    _WD_ARMED[0] = False



class RagError(Exception):
    def __init__(self, status, body):
        super().__init__("RAG %s" % status)
        self.status = status
        self.body = body


_REINDEXING_TEXT = {
    "en": "The search index is being rebuilt after an update. Try again in a few minutes.",
    "hu": "A keresési index egy frissítés után újraépül. Próbálja újra néhány perc múlva.",
    "da": "Søgeindekset genopbygges efter en opdatering. Prøv igen om nogle minutter.",
    "de": "Der Suchindex wird nach einem Update neu aufgebaut. Versuchen Sie es in einigen Minuten erneut.",
}


def _chat_rag_error(error, lang, query):
    body = error.body
    if error.status == 503 and isinstance(body, dict) and body.get("code", body.get("error")) == "reindexing":
        language = (lang or llm.detect_lang(query or "") or "en").lower().split("-")[0]
        language = {"english": "en", "hungarian": "hu", "danish": "da", "german": "de"}.get(language, language)
        text = _REINDEXING_TEXT.get(language, _REINDEXING_TEXT["en"])
        return dict(body, code="reindexing", error=text, message=text)
    return body


class BodyTooLarge(Exception):
    pass


class _ChunkedReader:
    """`read(n)` over a `Transfer-Encoding: chunked` body, so a streamed
    upload is written to quarantine piece by piece instead of held in memory.
    Returns b"" at the end; a malformed framing raises ValueError."""

    def __init__(self, rfile):
        self.rfile = rfile
        self.left = 0
        self.done = False

    def read(self, n):
        if self.done:
            return b""
        if self.left == 0:
            line = self.rfile.readline(_CHUNK_LINE_MAX)
            if not line:
                raise ValueError("chunked body ended early")
            try:
                self.left = int(line.split(b";", 1)[0].strip(), 16)
            except ValueError:
                raise ValueError("malformed chunk size")
            if self.left == 0:
                while self.rfile.readline(_CHUNK_LINE_MAX) not in (b"\r\n", b"\n", b""):
                    pass
                self.done = True
                return b""
        block = self.rfile.read(min(n, self.left))
        if not block:
            raise ValueError("chunked body ended early")
        self.left -= len(block)
        if self.left == 0:
            self.rfile.read(2)
        return block


# Real VVS-User / VVS-Drive values only ever arrive from the ViVeSecBox tunnel,
# so log each pair once — they are needed to address a user's drive on ws-fs.
_SEEN_IDENTITIES = set()


def _no_drive(drive):
    """True when a VVS-Drive value names a bare prefix, not a drive in it."""
    return corpus.norm(str(drive or "").strip()) in corpus.prefixes()


def _log_new_identity(user, drive, raw_drive):
    key = (user, drive)
    if key in _SEEN_IDENTITIES:
        return
    _SEEN_IDENTITIES.add(key)
    sys.stderr.write("[adapter] VVS identity: user=%r drive=%r (header=%s)\n"
                     % (user, drive, raw_drive))
    sys.stderr.flush()


# Upload bodies are read fully into memory, so cap them; the RAG's own check
# already refuses oversized files before the content call.
MAX_BODY_BYTES = int(os.environ.get("ADAPTER_MAX_BODY_BYTES", str(512 * 1024 * 1024)))
_CHUNK_LINE_MAX = 65536


# -- quick actions (function specification v2) --------------------------------
# The box UI sends an explicit {"action": "search", "mode": "files"|"text"}
# payload; a typed "#search ..." / "#summary ..." (and #report/#tracking/
# #presentation/#memo) query prefix selects the same action. For #search a
# leading "files:"/"file:" marker selects filename mode. The synthesis actions
# (summary/report/tracking/presentation/memo) all run the grounded path with a
# structured-output task instruction; presentation/memo additionally accept
# `audience`/`purpose` payload parameters (the box UI dialog answers).
_ACTIONS = ("search", "summary", "report", "tracking", "presentation", "memo",
            "analyze")
_ACTION_RE = re.compile(r"^[#/](\w+)\s*(.*)$", re.S)

# Bare "#action" (no query text): a retrieval seed aimed at the task's material.
# #analyze is absent on purpose: it never retrieves, and without a file it is
# rejected anyway.
_BARE_QUERY = {
    "summary": "meeting transcript decisions action items",
    "report": "weekly status update completed in-progress tasks blockers milestones",
    "tracking": "project milestones tasks status timeline owners deadlines",
    "presentation": "project overview data analysis results proposal next steps",
    "memo": "decision options analysis risks costs implications alternatives",
}
# Synthesis tasks need broader context coverage than a point question.
_DEFAULT_TOP_K = {"summary": 8, "report": 10, "tracking": 10,
                  "presentation": 10, "memo": 10}
# Task parameters accepted from the payload: the quick-action dialog answers
# ("AI Box Quick-action function upgrade"). They shape framing and depth only;
# the grounding rules always win.
_PARAM_KEYS = ("audience", "purpose", "coverage", "report_type", "aspect",
               "keywords", "outcome", "situation", "extra")

# An analysis that silently covered only part of the file would be worse than
# no analysis, so a truncated whole-document read says so, in the user's
# language (adapter/llm.py _REFUSALS uses the same language names).
_ANALYZE_TRUNCATED_NOTE = {
    "Hungarian": ("_Megjegyzés: a dokumentum túl hosszú volt egyetlen "
                  "elemzéshez — az első %d szakasz (a(z) összesen %d-ből) "
                  "került feldolgozásra._"),
    "English": ("_Note: the document was too long for a single analysis — the "
                "first %d of %d sections were processed._"),
    "Danish": ("_Bemærk: dokumentet var for langt til én analyse — de første "
               "%d af %d afsnit blev behandlet._"),
    "German": ("_Hinweis: Das Dokument war für eine einzelne Analyse zu lang — "
               "die ersten %d von %d Abschnitten wurden ausgewertet._"),
}


def _analyze_truncation_note(doc, lang):
    template = _ANALYZE_TRUNCATED_NOTE.get(lang or "", _ANALYZE_TRUNCATED_NOTE["English"])
    return template % (doc.get("chunks_used") or 0, doc.get("chunks_total") or 0)


# When the document does not fit the model at all, say so plainly instead of
# letting a one-word stub be rendered as a confident analysis.
_ANALYZE_TOO_LARGE = {
    "Hungarian": ("Ez a dokumentum túl nagy ahhoz, hogy egyetlen elemzésben "
                  "feldolgozható legyen (%d szakasz fért be a(z) %d-ből). "
                  "Kérdezz rá konkrét részletre, vagy válassz rövidebb "
                  "dokumentumot."),
    "English": ("This document is too large to analyse in a single pass "
                "(%d of %d sections fit). Ask about a specific part of it, or "
                "choose a shorter document."),
    "Danish": ("Dette dokument er for stort til at blive analyseret på én gang "
               "(%d af %d afsnit kunne medtages). Spørg om en bestemt del af "
               "det, eller vælg et kortere dokument."),
    "German": ("Dieses Dokument ist zu groß für eine einzelne Analyse "
               "(%d von %d Abschnitten haben gepasst). Fragen Sie nach einem "
               "bestimmten Teil oder wählen Sie ein kürzeres Dokument."),
}


def _analyze_too_large_message(doc, lang):
    template = _ANALYZE_TOO_LARGE.get(lang or "", _ANALYZE_TOO_LARGE["English"])
    return template % (doc.get("chunks_used") or 0, doc.get("chunks_total") or 0)


_GENERATION_INCOMPLETE = {
    "Hungarian": "A válasz előállítása nem fejeződött be. Próbálja újra.",
    "English": "The answer generation did not complete. Please try again.",
    "Danish": "Svaret blev ikke færdiggjort. Prøv igen.",
    "German": "Die Antworterstellung wurde nicht abgeschlossen. Bitte versuchen Sie es erneut.",
}


def _generation_incomplete_message(lang):
    return _GENERATION_INCOMPLETE.get(lang or "", _GENERATION_INCOMPLETE["English"])


def _fit_analyze_window(contexts, document):
    """Bound the whole-document context by characters so the prompt cannot eat
    the model's context window and starve generation. Reports the cut."""
    kept, used = [], 0
    for c in contexts:
        text = c.get("text") or ""
        if kept and used + len(text) > ANALYZE_MAX_CHARS:
            break
        used += len(text)
        kept.append(c)
    if len(kept) < len(contexts):
        document = dict(document)
        document["chunks_used"] = len(kept)
        document["truncated"] = True
        document["limited_by"] = "model_context_window"
    return kept, document


def parse_action(payload, query):
    """Return (action, mode, query) for one /ui request. Unknown actions are
    ignored (plain grounded ask); explicit payload fields win over the typed
    #prefix form. Modes only exist for the search action."""
    action = (payload.get("action") or "").strip().lower() or None
    mode = (payload.get("mode") or "").strip().lower() or None
    q = query
    if not action:
        m = _ACTION_RE.match(query or "")
        if m and m.group(1).lower() in _ACTIONS:
            action = m.group(1).lower()
            q = m.group(2).strip()
    if action not in _ACTIONS:
        return None, None, query
    if action == "search":
        low = q.lower()
        if mode not in ("files", "text"):
            mode = "files" if low.startswith(("files:", "file:")) else "text"
        if low.startswith(("files:", "file:")):
            q = q.split(":", 1)[1].strip()
    else:
        mode = None
    return action, mode, q


def _file_search(req_scope, pattern, access=None):
    """#search files: — filename lookup over the metadata mirror, across every
    drive in scope (spec F7 UX 2.A). No LLM involved; deterministic. The
    active drive is searched first, so it keeps its share of a capped result.
    Hidden files are filtered before the cap, so the count never includes
    them (E03)."""
    budget = FILE_SEARCH_LIMIT + 1
    matches = []
    visible = _visible(access) if access is not None else None
    for root in req_scope.drive_roots:
        if len(matches) >= budget:
            break
        matches.extend(MIRROR.find(root, pattern, files_only=True,
                                   limit=budget - len(matches), visible=visible))
    truncated = len(matches) > FILE_SEARCH_LIMIT
    if truncated:
        matches = matches[:FILE_SEARCH_LIMIT]
    lines = ["%s" % m["path"] for m in matches]
    header = "Talált fájlok (%d%s):" % (len(matches), "+" if truncated else "")
    answer = header + ("\n- " + "\n- ".join(lines) if lines else " nincs találat")
    return {"ok": True, "drive": req_scope.active_root, "action": "search",
            "mode": "files",
            "pattern": pattern, "files": matches, "answer": answer,
            "truncated": truncated, "limit": FILE_SEARCH_LIMIT,
            "backend": "mirror", "citations": [], "hits": []}


class _AnyEvent:
    """is_set() when any of the events is (the job's own and the heavy slot's)."""

    def __init__(self, *events):
        self.events = [e for e in events if e is not None]

    def is_set(self):
        return any(e.is_set() for e in self.events)


def _read_all(args, query, lang, req_scope, access, job_id, user, drive, cancel_event,
              stage_callback):
    """The planner's full reading (deep.py), run in the heavy slot so its many
    model calls queue with the other heavy work. Returns (coverage note, finding
    contexts within the scope, info)."""
    if stage_callback:
        stage_callback("queued", 0, 0)
    try:
        with HEAVY_SCHEDULER.slot(job_id, user, drive) as slot_cancel:
            contexts, info = deep.read_all(
                rag_post_json, {"corpus_ids": list(req_scope.corpus_ids),
                                "tenant_id": TENANT_ID, "access": access.as_rag()},
                query, args["terms"], lang, args.get("mode", "any"),
                cancel_event=_AnyEvent(cancel_event, slot_cancel), progress=stage_callback)
    except scheduler.QueueCancelled:
        raise llm.GenerationCancelled("cancelled while waiting for the heavy slot")
    found = [c for c in contexts[1:] if req_scope.contains_path(c.get("source_path") or "")]
    return contexts[:1], found, info


def _analyze_document(target, req_scope, access, query, lang, cancel_event, stage_callback,
                      slot=None, user=None):
    """Every passage of ONE file for an analysis: (contexts, document, coverage
    note, info). A file that fits the window is the context as is; a larger one
    is read in parts (E10a), inside the heavy slot when `slot` (job_id, user,
    drive) says the caller does not hold it yet. The parts `user` read in an
    earlier, unfinished run of the same analysis are not read again."""
    try:
        target_corpus = req_scope.corpus_id_for_path(target)
    except ValueError:
        # A bare filename (no drive prefix) is resolved by name inside the
        # first corpus in scope; a path outside the scope is never reached.
        target_corpus = req_scope.corpus_ids[0]
    res = rag_post_json("/rag/document_context",
                        {"corpus_id": target_corpus, "tenant_id": TENANT_ID,
                         "source_path": corpus.norm(target),
                         "max_context_tokens": ANALYZE_DOC_MAX_TOKENS if ANALYZE_FULL
                         else ANALYZE_MAX_CONTEXT_TOKENS,
                         "access": access.as_rag()})
    contexts = res.get("contexts", [])
    document = res.get("document") or {}
    if not (ANALYZE_FULL and contexts and (document.get("truncated") or sum(
            len(c.get("text") or "") for c in contexts) > ANALYZE_MAX_CHARS)):
        contexts, document = _fit_analyze_window(contexts, document)
        return contexts, document, [], None
    if slot is None:
        note, parts, info = _read_document(contexts, document, query, lang, cancel_event,
                                           stage_callback, user)
    else:
        if stage_callback:
            stage_callback("queued", 0, 0)
        try:
            with HEAVY_SCHEDULER.slot(*slot) as slot_cancel:
                note, parts, info = _read_document(contexts, document, query, lang,
                                                   _AnyEvent(cancel_event, slot_cancel),
                                                   stage_callback, user)
        except scheduler.QueueCancelled:
            raise llm.GenerationCancelled("cancelled while waiting for the heavy slot")
    return parts, dict(document, truncated=False), note, info


def _read_document(chunks, document, query, lang, cancel_event, stage_callback, user=None):
    """E10a whole-document analysis of a file too large for one call (deep.py):
    every passage of it, in parts. The caller already runs in the heavy slot
    (analyze is a heavy job). Returns (coverage note, part summaries, info)."""
    name = (document.get("source_path") or document.get("title") or "").rsplit("/", 1)[-1]
    task = (query or "").strip() or ANALYZE_DEFAULT_TASK
    num_ctx = ANALYZE_NUM_CTX or None
    checkpoint = ANALYSIS_CHECKPOINTS.open(
        user, chunks, task, lang, llm.GEN_MODEL,
        {"part_chars": deep.DOC_BATCH_CHARS, "num_ctx": num_ctx,
         "prompt": hashlib.sha256(deep.SECTION_SYSTEM.encode("utf-8")).hexdigest()})
    contexts, info = deep.read_document(
        chunks, task, lang, name or None, chunks_total=document.get("chunks_total"),
        cancel_event=cancel_event, progress=stage_callback, num_ctx=num_ctx,
        budget=ANALYZE_MAX_CHARS * 6 // 10, checkpoint=checkpoint)
    return contexts[:1], contexts[1:], dict(info, kind="document")


def _review_plan(query, req_scope, access, source_paths, question=None):
    """R-M5: the files an Office chat question that needs every file is read on:
    {kind, files, basis, anchored_from, question}, or None when the plain search
    answers it. The named or selected files (a selected folder: its files), else
    the folder the question names, else the whole scope; our own earlier outputs
    only when named. Above FULL_REVIEW["max_files"] the files the task proposal
    and the content search rank best are read (_review_anchor), `anchored_from`
    says of how many. `question` is the
    follow-up rewritten as a standalone question (the map step reads it)."""
    question = question or query
    kind = full_review.kind(query) or full_review.kind(question)
    if kind is None:
        return None
    named = [corpus.norm(str(path)).rstrip("/") for path in source_paths or () if path]
    scope_files = _suggest_files(req_scope, access, named)
    if named:
        files = [f for f in scope_files if any(workpack.under(f, n) for n in named)]
        basis = full_review.BASIS_NAMED
    else:
        folders = named_files.folders(query, req_scope.drive_roots, scope_files)
        files = [f for f in scope_files if any(workpack.under(f, d) for d in folders)] \
            if folders else scope_files
        basis = full_review.BASIS_FOLDER if folders else full_review.BASIS_SCOPE
        if len(folders) > 1:
            files = _review_folders(query, req_scope, access, scope_files, folders, files)
    if not files:
        return None
    anchored_from = None
    if len(files) > FULL_REVIEW["max_files"]:
        anchored_from, files = len(files), _review_anchor(question, req_scope, access, files)
        if not files:
            return None
    return {"kind": kind, "files": files, "basis": basis, "anchored_from": anchored_from,
            "question": question}


def _review_folders(query, req_scope, access, scope_files, folders, files):
    """The files of a review whose question names several folders (AE15): the
    folders the task proposal takes whole among them (office_suggest.propose with
    the same `within` and limits as _suggest), so the chat counts the files the
    proposal card does ("Árajánlatok ... 2021" named every Árajánlatok and 2021
    folder: 824 files against the card's 292). A proposal of single files, or
    none, leaves every file of the named folders."""
    max_files = min(OFFICE_TASK["max_files"], office_task.MAX_ITEMS)
    try:
        proposal = office_suggest.propose(
            query, req_scope.drive_roots, scope_files, max_files=max_files,
            within=folders, max_total=OFFICE_TASK["max_files"] * OFFICE_TASK["max_batches"],
            headers=_suggest_headers(req_scope, access, scope_files),
            identified=_suggest_identified(query, req_scope, access),
            **_suggest_passages(query, req_scope, access))
    except (RagError, OSError, ValueError) as e:
        sys.stderr.write("[adapter] review folders: proposal failed: %s\n" % e)
        return files
    groups = proposal.get("groups") or []
    if not groups or not all(group.get("whole") for group in groups):
        return files
    chosen = set(proposal.get("files") or ())
    narrowed = [f for f in files if f in chosen]
    return narrowed or files


def _folder_notice(query, req_scope, access, narrowed, lang):
    """42/6 (AE13): what an Office chat says about the folder its question names:
    a one-letter typo read as a folder that narrowed the search, or a folder name
    found nowhere on the drive (the name narrowed nothing). (note, info); ("", None)
    when there is nothing to say. Never changes the scope."""
    readings = named_files.folder_readings(query, req_scope.drive_roots,
                                           _suggest_files(req_scope, access))
    if readings["folders"]:
        typos = readings["typos"] if narrowed else []
        if not typos:
            return "", None
        return (named_files.typo_note(lang, typos, req_scope.drive_roots),
                {"typos": [{"typed": typed, "folder": folder} for folder, typed in typos]})
    unknown = named_files.unnamed_folder(query)
    if unknown is None:
        return "", None
    return named_files.unknown_note(lang, unknown), {"unknown": unknown}


def _review_anchor(question, req_scope, access, files):
    """The FULL_REVIEW["anchor_files"] files a review of too many files reads (X34):
    those the task proposal's weighing picks (office_suggest.propose: the names,
    folders, table headers, identifiers and passages of the files, by unit; what
    the chat's focus weighs too), those with passages first, then the content
    search's best files. The search alone missed a log and an export whose rows
    write none of the question's words while their names and columns do."""
    limit = FULL_REVIEW["anchor_files"]
    pool = set(files)
    passages = _suggest_passages(question, req_scope, access, within=pool)
    content = passages["content_paths"]
    ranked = list(dict.fromkeys(content))
    proposal = office_suggest.propose(
        question, req_scope.drive_roots, files, max_files=FULL_REVIEW["max_files"],
        max_total=FULL_REVIEW["max_files"], headers=_suggest_headers(req_scope, access, files),
        identified=_suggest_identified(question, req_scope, access), **passages)
    picked = [path for path in proposal.get("files") or [] if path in pool]
    # The proposal's files with passages first, best first; then the rest of it.
    order = {path: i for i, path in enumerate(ranked)}
    picked = sorted(picked, key=lambda path: order.get(path, len(order)))
    chosen = picked[:limit]
    chosen += [path for path in ranked if path not in chosen][:limit - len(chosen)]
    return chosen


def _record_sources(req_scope, access):
    """52/10: the imported registers that keep their rows and have a folder this
    caller may see (graph /query/records, rows: false); [] when the route is off or
    the graph cannot be asked (the plan then has no records tool)."""
    if not RECORD_TABLE:
        return []
    check = _visible(access)
    try:
        res = GRAPH.post("/query/records", {"corpus_ids": list(req_scope.corpus_ids),
                                            "access": access.as_rag(), "rows": False})
    except graph.GraphError as e:
        sys.stderr.write("[adapter] records: graph unavailable: %s\n" % e)
        return []
    return record_table.visible_sources(
        res, lambda path: req_scope.contains_path(path) and check(path))


def _register_tally(query, lang, req_scope, access, source_paths):
    """register_tally.tally over the tables of the scope the caller may see; None
    when the question asks for no count or total, or the RAG cannot be read (the
    answer then comes from the search alone)."""
    check = _visible(access)

    def visible(path):
        return bool(path) and req_scope.contains_path(path) and check(path)

    def list_tables():
        res = rag_post_json("/rag/table_headers",
                            {"corpus_id": req_scope.corpus_id, "tenant_id": TENANT_ID,
                             "corpus_ids": list(req_scope.corpus_ids),
                             "access": access.as_rag()})
        return [entry for entry in res.get("documents") or []
                if isinstance(entry, dict) and visible(entry.get("path"))]

    def read_table(path):
        try:
            corpus_id = req_scope.corpus_id_for_path(path)
        except ValueError:
            return [], None
        res = rag_post_json("/rag/document_context",
                            {"corpus_id": corpus_id, "tenant_id": TENANT_ID,
                             "source_path": corpus.norm(path),
                             "max_context_tokens": ANALYZE_DOC_MAX_TOKENS,
                             "access": access.as_rag()})
        document = res.get("document") or {}
        # The RAG falls back to a same-named file elsewhere: only this one counts.
        if corpus.norm(document.get("source_path") or path) != corpus.norm(path):
            return [], None
        return [c for c in _visible_contexts(res.get("contexts") or [], access)
                if corpus.norm(c.get("source_path") or "") == corpus.norm(path)], document

    only = {corpus.norm(path) for path in source_paths} if source_paths else None
    try:
        return register_tally.tally(query, aggregate.LANG_CODES.get(lang or ""), list_tables,
                                    read_table, only=only)
    except (RagError, OSError, ValueError) as e:
        sys.stderr.write("[adapter] register count unavailable: %s\n" % e)
        return None


def _register_compare(query, files, req_scope, access, fetched=None):
    """register_compare.compare over the tables among `files` (X34), each read
    whole from the RAG (or taken from `fetched`, {path: document_context response}
    of the full review); None when the question asks for nothing missing or
    contradicting, no two tables share records, or the RAG cannot be read."""
    if not register_compare.asks(query):
        return None
    tables = [path for path in dict.fromkeys(files or ())
              if workpack.extension(path) in office_suggest.TABLE_EXTENSIONS]
    if len(tables) < 2:
        return None
    check = _visible(access)
    read, documents = [], {}
    try:
        for path in tables[:register_compare.MAX_TABLES]:
            if not (req_scope.contains_path(path) and check(path)):
                continue
            try:
                corpus_id = req_scope.corpus_id_for_path(path)
            except ValueError:
                continue
            res = (fetched or {}).get(path)
            if res is None:
                res = rag_post_json("/rag/document_context",
                                    {"corpus_id": corpus_id, "tenant_id": TENANT_ID,
                                     "source_path": corpus.norm(path),
                                     "max_context_tokens": ANALYZE_DOC_MAX_TOKENS,
                                     "access": access.as_rag()})
            document = res.get("document") or {}
            # The RAG falls back to a same-named file elsewhere: only this one counts.
            if corpus.norm(document.get("source_path") or path) != corpus.norm(path):
                continue
            read.append((path, [c for c in _visible_contexts(res.get("contexts") or [], access)
                                if corpus.norm(c.get("source_path") or "") == corpus.norm(path)]))
            documents[path] = document
        return register_compare.compare(query, read, documents)
    except (RagError, OSError, ValueError) as e:
        sys.stderr.write("[adapter] register comparison unavailable: %s\n" % e)
        return None


def _whole_tables(contexts, req_scope, access, reads=None):
    """whole_table.whole over the passages, each table file read whole from the RAG
    (its document_context response kept in `reads`, {path: response}, for the register
    comparison after it); the passages unchanged when the RAG cannot be read."""
    check = _visible(access)

    def read(path):
        if not (req_scope.contains_path(path) and check(path)):
            return [], None
        try:
            corpus_id = req_scope.corpus_id_for_path(path)
        except ValueError:
            return [], None
        res = rag_post_json("/rag/document_context",
                            {"corpus_id": corpus_id, "tenant_id": TENANT_ID,
                             "source_path": corpus.norm(path),
                             "max_context_tokens": ANALYZE_DOC_MAX_TOKENS,
                             "access": access.as_rag()})
        if reads is not None:
            reads[path] = res
        document = res.get("document") or {}
        # The RAG falls back to a same-named file elsewhere: only this one counts.
        if corpus.norm(document.get("source_path") or path) != corpus.norm(path):
            return [], None
        return [c for c in _visible_contexts(res.get("contexts") or [], access)
                if corpus.norm(c.get("source_path") or "") == corpus.norm(path)], document

    try:
        return whole_table.whole(contexts, read)
    except (RagError, OSError, ValueError) as e:
        sys.stderr.write("[adapter] whole table unavailable: %s\n" % e)
        return contexts, []


def _cost_margin(query, contexts, files, req_scope, access, fetched):
    """unbilled_fees.precompute and cost_margin.precompute over the table files among the
    passages and `files` (the focus or the review's files), each read whole from the RAG
    or taken from `fetched` ({path: document_context response}, extended here); the cost
    rate from the passages, else from the other `files`; the fee items from the whole
    text files among both. [(debug key, result)] of what was worked out; [] when nothing
    is or the RAG cannot be read (43/1, 43/2, AE2)."""
    if not (cost_margin.asks(query) or unbilled_fees.asks(query)):
        return []
    check = _visible(access)
    paths = [c.get("source_path") for c in contexts if c.get("source_path")]
    paths = [p for p in dict.fromkeys(paths + list(files or ())) if p]

    def read(path):
        if not (req_scope.contains_path(path) and check(path)):
            return [], None
        try:
            corpus_id = req_scope.corpus_id_for_path(path)
        except ValueError:
            return [], None
        res = fetched.get(path)
        if res is None:
            res = rag_post_json("/rag/document_context",
                                {"corpus_id": corpus_id, "tenant_id": TENANT_ID,
                                 "source_path": corpus.norm(path),
                                 "max_context_tokens": ANALYZE_DOC_MAX_TOKENS,
                                 "access": access.as_rag()})
            fetched[path] = res
        document = res.get("document") or {}
        # The RAG falls back to a same-named file elsewhere: only this one counts.
        if corpus.norm(document.get("source_path") or path) != corpus.norm(path):
            return [], None
        return [c for c in _visible_contexts(res.get("contexts") or [], access)
                if corpus.norm(c.get("source_path") or "") == corpus.norm(path)], document

    tables = [p for p in paths if workpack.extension(p) in office_suggest.TABLE_EXTENSIONS]
    others = [p for p in dict.fromkeys(files or ()) if p not in tables]
    texts = [(c.get("source_path") or "", c.get("text") or "") for c in contexts
             if c.get("origin") not in answer_guard.MODEL_ORIGINS]

    def more_texts():
        out = []
        for path in others[:cost_margin.MAX_TEXT_FILES]:
            chunks, _ = read(path)
            out.extend((path, c.get("text") or "") for c in chunks)
        return out

    out = []
    try:
        read_tables = []
        for path in tables[:cost_margin.MAX_TABLE_FILES]:
            chunks, document = read(path)
            if chunks and document is not None:
                read_tables.append((path, chunks, document))
                texts.extend((path, c.get("text") or "") for c in chunks)
        surplus = None
        if unbilled_fees.asks(query):
            documents = []
            for path in [p for p in paths if p not in tables][:cost_margin.MAX_TEXT_FILES]:
                chunks, document = read(path)
                if chunks and document is not None:
                    documents.append((path, chunks, document))
            surplus = unbilled_fees.precompute(query, read_tables, documents)
            if surplus is not None:
                out.append(("unbilled_fees", surplus))
        costed = cost_margin.precompute(
            query, read_tables, texts, more_texts,
            surplus=bool(surplus and surplus["contexts"][0].get("surpluses")))
        if costed is not None:
            out.append(("cost_margin", costed))
    except (RagError, OSError, ValueError) as e:
        sys.stderr.write("[adapter] cost pre-calculation unavailable: %s\n" % e)
    return out


def _task_figures(query, built, req_scope, access):
    """44/7: the box's own pre-calculation of a task's figures (_cost_margin) over the
    files of its work pack, read from the index like the chat's; [] when the request
    asks for none or nothing is worked out (the engine plans as before)."""
    if not task_figures.asks(query):
        return []
    paths = [pack_file.path for pack_file in built.ready()]
    if not paths:
        return []
    try:
        return _cost_margin(query, [], paths, req_scope, access, {})
    except Exception as e:  # noqa: BLE001 -- no pre-calculation: the plan computes alone
        sys.stderr.write("[adapter] task pre-calculation unavailable: %s\n" % e)
        return []


def _focus_tables(contexts, req_scope, access, source_paths):
    """The files an Office chat's focus compares registers in (X34): the named or
    selected files, else every visible file of the scope in a unit
    (office_suggest.unit: a folder, or one code's files in it) a passage came from."""
    named = [corpus.norm(str(path)).rstrip("/") for path in source_paths or () if path]
    scope_files = _suggest_files(req_scope, access, named)
    if named:
        return [f for f in scope_files if any(workpack.under(f, n) for n in named)]
    units = {office_suggest.unit(c.get("source_path")) for c in contexts
             if c.get("source_path")}
    return [f for f in scope_files if office_suggest.unit(f) in units]


def _record_pin(naming, contexts, req_scope, access, source_paths, office_focus):
    """record_pin.pin over the caller's scope (X16): the passages that write a
    record identifier the question names, the record's row first, before the
    search's. Inside the named files, or the files an Office chat focused on by a
    code or a folder; else the whole scope. (contexts, info); info is None when
    the question names no identifier, and a failed lookup leaves the search's."""
    if not record_pin.identifiers(naming):
        return contexts, None
    allowed = _pin_allowed(naming, req_scope, access, source_paths, office_focus)

    def match(term):
        res = rag_post_json("/rag/match_chunks",
                            {"corpus_ids": list(req_scope.corpus_ids), "terms": [term],
                             "limit": record_pin.MATCH_LIMIT, "access": access.as_rag()})
        return _visible_contexts(res.get("chunks") or [], access)

    try:
        return record_pin.pin(naming, match, contexts, MAX_CONTEXT_TOKENS, allowed=allowed)
    except (RagError, OSError, ValueError) as e:
        sys.stderr.write("[adapter] named record lookup unavailable: %s\n" % e)
        return contexts, None


def _pin_allowed(naming, req_scope, access, source_paths, office_focus):
    """Where a record lookup may take its rows from: the caller's scope and ACL, inside the
    named files, or the files an Office chat focused on by a code or a folder."""
    check = _visible(access)
    named = [corpus.norm(str(path)).rstrip("/") for path in source_paths or () if path]
    narrowed = None
    if named:
        narrowed = lambda path: any(workpack.under(path, n) for n in named)  # noqa: E731
    elif office_focus and office_focus.get("basis") in (chat_focus.BASIS_CODE,
                                                        chat_focus.BASIS_FOLDER):
        chosen, _, _ = chat_focus.focus(naming, _suggest_files(req_scope, access),
                                        list(req_scope.drive_roots))
        chosen = set(chosen)
        narrowed = lambda path: path in chosen  # noqa: E731

    def allowed(path):
        return (bool(path) and req_scope.contains_path(path) and check(path)
                and (narrowed is None or narrowed(path)))
    return allowed


def _linked_records(naming, contexts, req_scope, access, source_paths, office_focus):
    """linked_records.link over the caller's scope (AJ12): the register rows the codes of
    the passages' documents point to, inside the same files a record lookup of `naming`
    may use (_pin_allowed). (contexts, info); a failed lookup leaves the passages."""
    def match(terms):
        res = rag_post_json("/rag/match_chunks",
                            {"corpus_ids": list(req_scope.corpus_ids), "terms": list(terms),
                             "limit": linked_records.MATCH_LIMIT, "access": access.as_rag()})
        return _visible_contexts(res.get("chunks") or [], access)

    try:
        allowed = _pin_allowed(naming, req_scope, access, source_paths, office_focus)
        return linked_records.link(contexts, match, MAX_CONTEXT_TOKENS, allowed=allowed)
    except (RagError, OSError, ValueError) as e:
        sys.stderr.write("[adapter] linked record lookup unavailable: %s\n" % e)
        return contexts, None


def _full_review(plan, lang, req_scope, access, job_id, user, drive, cancel_event,
                 stage_callback):
    """Read the plan's files whole for the question (full_review.review) in the
    heavy slot, so every model call of it queues with the other heavy work and is
    "task" work on the GPU gate. Returns (contexts, note, info); info["offer"]
    says that the files left unread call for a task."""
    def fetch(path):
        if workpack.extension(path) not in workpack.READABLE_EXTENSIONS:
            return []
        try:
            corpus_id = req_scope.corpus_id_for_path(path)
        except ValueError:
            return []
        res = rag_post_json("/rag/document_context",
                            {"corpus_id": corpus_id, "tenant_id": TENANT_ID,
                             "source_path": corpus.norm(path),
                             "max_context_tokens": ANALYZE_DOC_MAX_TOKENS,
                             "access": access.as_rag()})
        # The register comparison (X34) reads the same tables again from here.
        plan.setdefault("fetched", {})[path] = res
        return _visible_contexts(res.get("contexts") or [], access)

    if stage_callback:
        stage_callback("queued", 0, 0)
    waiting, queued = time.time(), None
    try:
        with HEAVY_SCHEDULER.slot(job_id or uuid.uuid4().hex, user, drive) as slot_cancel:
            queued = round(time.time() - waiting, 1)
            contexts, note, info = full_review.review(
                plan["files"], plan["question"], plan["kind"], lang, fetch,
                settings_=FULL_REVIEW,
                basis=plan["basis"], anchored_from=plan["anchored_from"],
                cancel_event=_AnyEvent(cancel_event, slot_cancel), progress=stage_callback)
    except scheduler.QueueCancelled:
        raise llm.GenerationCancelled("cancelled while waiting for the heavy slot")
    info["offer"] = bool(plan["anchored_from"] is not None or info["not_read"])
    # V6: the wait for the heavy slot (a running task) is apart from the review itself.
    info["queued_seconds"] = queued
    return contexts, note, info


# E32 S6: a chat request written on a sample ("the same way", "based on the sample").
_SAMPLE_REQUEST = re.compile(
    r"\bugyan[ií]gy|\bugyan[uú]gy|\bmint[aá]\w*\s+(?:alapj[aá]n|szerint)|\bmint[aá]j[aá]ra"
    r"|\bmint[aá]ra\b|\bsablon\w*\s+(?:alapj[aá]n|szerint)|\bsablonra\b"
    r"|\bthe same way\b|\bsame (?:format|layout|structure)\b"
    r"|\blike the (?:sample|template|example)\b"
    r"|\b(?:based on|following|according to|as in) the (?:sample|template|example)\b"
    r"|\b(?:nach|gem[aä](?:ß|ss)) (?:der |dem )?(?:vorlage|muster)\b"
    r"|\bwie (?:die |das |der |im )?(?:vorlage|muster)\b|\bgenauso\b|\bauf die gleiche art\b"
    r"|\b(?:efter|som|ligesom) (?:skabelonen|eksemplet|forl[aæ]gget)\b|\bp[aå] samme m[aå]de\b",
    re.IGNORECASE)


def _chat_sample(query, paths):
    """The sample of an Office chat request among its named or selected files: the one
    sample_fill.suggest takes for a sample by its name, folder or template type, else
    the only Office document of a request written on a sample; None otherwise."""
    named = [str(path) for path in paths or () if path]
    found = sample_fill.suggest(named)
    if found:
        return found["path"]
    if not _SAMPLE_REQUEST.search(query or ""):
        return None
    documents = [path for path in named if sample_fill.format_of(path)]
    return documents[0] if len(documents) == 1 else None


def _answer(*args, **kwargs):
    """_answer_turn with the company background chosen for this question and
    this caller's clearance, and the caller's own profile (F1), in this thread
    only. A chat question is answered in its own language when it can be told,
    whatever the UI language the request carries (that stays the fallback for a
    short or mixed question); the profile's base language replaces both only
    when the user asked for that in it. A quick action keeps the request's
    language: the UI adds English words (file hints) to its query."""
    user = args[0] if args else kwargs.get("user")
    query = args[2] if len(args) > 2 else kwargs.get("query")
    action = args[5] if len(args) > 5 else kwargs.get("action")
    if kwargs.get("access") is None:
        # No directory lookup here: group membership stays unknown (fail-closed).
        kwargs["access"] = ACL.access_for(user, None, None)
    mine = USER_PROFILES.profile(user)
    forced = user_profile.answer_language(mine)
    if not forced and action is None:
        forced = llm.detect_lang(query or "") or None
    if forced:
        if len(args) > 4:
            args = args[:4] + (forced,) + args[5:]
        else:
            kwargs["lang"] = forced
    with llm.organisation_for(query, _clearance_of(kwargs["access"])), \
            llm.user_background(user_profile.prompt_block(mine),
                                user_profile.clean_or_empty(mine)["address"]), \
            llm.recorded_calls(), llm.traced_calls():
        return _answer_turn(*args, **kwargs)


def _record_table_answer_fallback(contexts):
    """The exact full result to show when a record-table model answer is empty."""
    return next((c.get("fallback") for c in contexts or ()
                 if c.get("origin") == record_table.ORIGIN
                 and (c.get("fallback") or "").strip()), None)


def _own_profile_sources(user, question, access, lang):
    """Test 8 (X18, X19): the profile passages a question about the user's own
    organisation or about the user themselves is answered from, cited like a document:
    the approved company facts up to the caller's clearance (company_profile.asked), and
    the caller's own profile (user_profile.asked; nobody else's). [] when the question
    asks about neither or the profile says nothing."""
    out = []
    try:
        facts = COMPANY.facts()
    except Exception:  # noqa: BLE001 -- an unreadable profile gives no passage
        facts = []
    if facts and company_profile.asked(question, _office_own_names()):
        company = company_profile.profile_context(facts, _clearance_of(access), lang)
        if company is not None:
            out.append(company)
    if user_profile.asked(question):
        mine = user_profile.source_context(USER_PROFILES.profile(user), lang)
        if mine is not None:
            out.append(mine)
    return out


def _profile_guard(answer, question, contexts, own_sources, lang, office_arg):
    """X29: the answer to a question about the own organisation or the user, held to
    the profile passages it was given (by their [#n] in `contexts`): the box answers
    from the company profile when the answer leaves out an asked field it holds (another
    company's name instead of ours) or says nothing was found; from the user's own
    profile when it says nothing was found. None: the answer stays."""
    if office_arg is not None:
        missing = _office_missing(answer, contexts, lang, office_arg)
    else:
        text = (answer or "").strip()
        cited = set(re.findall(r"\[#(\d+)\]", text)) & {
            str(position) for position in range(1, len(contexts) + 1)}
        missing = text in (llm.refusal(lang), confidence.standard_refusal(lang)) or (
            not cited and office_grounding.admits_missing(text))
    ours = {id(context) for context in own_sources}
    for ref, context in enumerate(contexts, 1):
        if id(context) not in ours:
            continue
        if context.get("origin") == "company-profile":
            replaced = company_profile.guard_answer(answer, question, context, ref, missing)
        else:
            replaced = user_profile.guard_answer(answer, context, ref, missing)
        if replaced is not None:
            return replaced
    return None


def _answer_turn(user, drive, query, top_k, lang, action=None, mode=None, files=None,
                 params=None, agent=None, history_snapshot=None, cancel_event=None,
                 progress_callback=None, req_scope=None, profile="grounded",
                 conversation_id=None, access=None, job_id=None, stage_callback=None,
                 thread_scope=None):
    """Run the agentic query pipeline for one (user, drive) turn: retrieve
    context (corpus = the VVS-Drive hard filter), synthesize a grounded answer
    with the conversation history, and record the exchange. Shared by the sync
    /ui/query path and the async /ui/ask job. May raise RagError.

    Quick actions: 'search'/files is a mirror filename lookup (no LLM); the
    synthesis actions (summary/report/tracking/presentation/memo) reuse the
    grounded path with a structured-output task instruction, an optional
    `files` source-filter (the box UI file picker) and optional `params`
    (audience/purpose dialog answers for presentation/memo). 'analyze' is the
    one action that bypasses retrieval: it reads the named file WHOLE, so the
    analysis cannot miss a section just because the question did not name it.
    Every generated answer carries a confidence score (spec: mandatory), and a
    detected hallucination (ungrounded number) suppresses the answer."""
    # V6 (test 6): where a slow turn spent its time, in the result and the log.
    timings = {}
    started = time.time()
    if req_scope is None:
        req_scope = scope.resolve(drive)
    if access is None:
        # No directory lookup here: group membership stays unknown (fail-closed).
        access = ACL.access_for(user, None, None)
    if action is not None:
        profile = "grounded"
    session_scope = chat_policy.history_scope(req_scope.session_scope, profile)
    if conversation_id and thread_scope:
        # A named thread lives under the entitled (un-narrowed) scope; the
        # handler already checked that it was started with this selection.
        session_scope = thread_scope
    if action == "search" and mode == "files":
        return {**_file_search(req_scope, query, access), "profile": "grounded"}
    # A request without `lang` (an API caller; the UI sends its language, which
    # _answer already replaced with the question's own when it could be told):
    # detect it from the question so the guard, the refusal and the audit footer
    # speak the user's language.
    if not lang:
        lang = llm.detect_lang(query) or None
    corpus_id = req_scope.corpus_id
    history = (SESSIONS.history(user, session_scope, conversation_id)
               if history_snapshot is None
               else [dict(turn) for turn in history_snapshot])
    if action is None and conversation_id and _office_agent_on():
        # R-M7: the thread's finished tasks are part of the conversation a
        # chat follow-up ("put it in a table") reads; only the ones whose
        # files this request may see.
        history = task_context.merge(history, _conversation_tasks(
            user, drive, conversation_id, req_scope, access))
    if action is None and _office_agent_on():
        # R-K9: a proposal card is not an answer: the question asked again after
        # its "Dismiss" is answered as asked, not from the card (T04).
        history = _without_cards(history)
    # Q10/T06: "put it in a table", "as a Word file" reshapes the previous answer:
    # its cited passages and files, the grounded path and the number check.
    reshape = None
    if action is None and not files and history and _office_agent_on():
        check = _visible(access)
        reshape = chat_followup.reshape(
            query, history, req_scope.corpus_ids,
            lambda path: req_scope.contains_path(path) and check(path))
    document = None
    # Conversational mode (plain asks only — quick actions are standalone
    # commands): a follow-up is rewritten into a self-contained retrieval
    # question, and a turn about the conversation itself skips retrieval and
    # is answered from the history instead of being refused for no-context.
    chat_only = False
    retrieval_query = query
    planned = None
    deep_info = None
    deep_note = []
    orchestrated = None  # (contexts, info) of the analyst-mode plan
    plan_timed_out = False
    domain = None
    if action is None and APP_MODE == APP_ANALYST and GRAPH.enabled:
        try:
            domain = orchestrator.for_caller(orchestrator.profile(GRAPH), access.as_rag())
        except graph.GraphError as e:
            sys.stderr.write("[adapter] orchestrator: graph unavailable: %s\n" % e)
    if domain is not None:
        vocab = orchestrator.vocabulary(domain, lang)
        investigate = orchestrator.investigate_config(domain, INVESTIGATE_RELATIONS,
                                                      INVESTIGATE_VIA, INVESTIGATE_BRANCH,
                                                      INVESTIGATE_MAX_ROWS,
                                                      INVESTIGATE_ANSWER_ROWS,
                                                      INVESTIGATE_SHARED_CONTACT)
        investigate_line = orchestrator.investigate_tool(domain, investigate, lang)
        examples = orchestrator.planner_examples(domain)
        record_sources = _record_sources(req_scope, access)
        table_line = record_table.planner_line(record_sources)
        # 54/1 (AL1): the planning rounds and the tools share one budget
        analysis_until = time.monotonic() + ANALYST_BUDGET
        with gpu_gate.within(ANALYST_BUDGET):
            planned = orchestrator.plan(query, history, lang, vocab, deep=DEEP_READ,
                                        investigate=investigate_line, examples=examples,
                                        table=table_line)
        plan_timed_out = planned is None and orchestrator.plan_timed_out()
    deep_call = None
    doc_call = None
    if planned is not None and planned["action"] == "tools":
        # A full reading is the document side of the plan, not a graph query;
        # so is the full analysis of one named file (E10a), which replaces it.
        reads = [c for c in planned["calls"] if c["tool"] == "read_all"]
        docs = [c for c in planned["calls"] if c["tool"] == "analyze_document"]
        doc_call = docs[0] if docs and DEEP_READ else None
        deep_call = reads[0] if reads and DEEP_READ and doc_call is None else None
        planned = dict(planned, calls=[c for c in planned["calls"]
                                       if c["tool"] not in orchestrator.DOCUMENT_TOOLS])
    if planned is not None:
        check = _visible(access)
        run = orchestrator.Run(
            GRAPH, {"corpus_ids": list(req_scope.corpus_ids), "access": access.as_rag()},
            lambda path: req_scope.contains_path(path) and check(path), lang,
            ORCHESTRATOR_MAX_FACTS, domain, name_join=GRAPH_NAME_JOIN, message=query,
            investigate=investigate, doc_refs=DOCUMENT_REFS, record_sources=record_sources,
            table_rows=RECORD_TABLE_ROWS, followup=bool(history),
            table_cache=RECORD_TABLE_CACHE, table_timeout=RECORD_TABLE_SQL_TIMEOUT)
        if planned["action"] == "clarify":
            question = planned["question"]
            try:
                # A partly named person is better asked back with the actual matches.
                question = run.name_options(query) or question
            except graph.GraphError as e:
                sys.stderr.write("[adapter] orchestrator: graph unavailable: %s\n" % e)
            return _clarify_result(user, drive, query, question, req_scope,
                                   session_scope, profile, conversation_id, agent, lang)
        if planned["action"] == "chat":
            chat_only = bool(history)
        else:
            retrieval_query = planned["search"] or query
        if planned["calls"]:
            try:
                with gpu_gate.within(max(0.0, analysis_until - time.monotonic())):
                    orchestrated = orchestrator.orchestrate(
                        run, planned,
                        lambda results: orchestrator.plan(query, history, lang, vocab, results,
                                                          deep=False,
                                                          investigate=investigate_line,
                                                          examples=examples,
                                                          table=table_line))
            except orchestrator.Clarify as e:
                return _clarify_result(user, drive, query, e.question, req_scope,
                                       session_scope, profile, conversation_id, agent, lang)
            except graph.GraphError as e:
                sys.stderr.write("[adapter] orchestrator: graph unavailable: %s\n" % e)
    elif reshape is not None:
        retrieval_query = reshape["question"]
    elif action is None and history:
        stage = time.time()
        retrieval_query, chat_only = llm.condense(query, history, lang)
        timings["condense"] = round(time.time() - stage, 1)
    retrieving = time.time()
    source_paths = [str(source) for source in (files or []) if source]
    if reshape is not None:
        source_paths = list(reshape["paths"])
    if not source_paths and action is None:
        # Regex names stop at whitespace; the mirror knows the real basenames.
        source_paths = named_files.resolve(MIRROR, req_scope.drive_roots, query,
                                           fallback=llm.source_files(query),
                                           visible=_visible(access))
    evidence_ids = []
    if reshape is not None:
        evidence_ids = list(reshape["ids"])
    elif action is None and not source_paths:
        from session import followup_evidence
        evidence_ids = followup_evidence(query, history, req_scope.corpus_ids)
    if source_paths or evidence_ids:
        chat_only = False
    doc_target = None
    if doc_call is not None:
        # The planner names the file as the user wrote it; the mirror knows the
        # real path among the files the caller may see.
        name = doc_call["args"]["file"]
        found = named_files.resolve(MIRROR, req_scope.drive_roots, name,
                                    fallback=llm.source_files(name) or [name],
                                    visible=_visible(access))
        doc_target = found[0] if found else None
    analysing = action == "analyze" or doc_target is not None
    # E32 S6: an Office chat request on a sample (named, selected or suggested by its
    # name) reads the sample whole, as an analysis reads its file; the other files are
    # searched as before. The Matrix AI is unchanged.
    chat_sample = None
    if (action is None and not analysing and source_paths and reshape is None
            and _office_agent_on()):
        chat_sample = _chat_sample(query, source_paths)
    # Test 8 (X18, X19): a question about the own organisation or about the user is
    # answered from the profiles too, as cited passages (a sample has its own).
    own_sources = []
    if action is None and not analysing and chat_sample is None and reshape is None:
        own_sources = _own_profile_sources(
            user, query if retrieval_query == query else "%s\n%s" % (query, retrieval_query),
            access, lang if lang is not None else llm.ANSWER_LANG)
        if own_sources:
            chat_only = False
    # R-M5: an Office chat question that needs every file (a list, a count, a total,
    # what is missing) reads its files whole instead of the best few passages. The
    # Matrix AI is unchanged.
    review_plan = None
    review_info = None
    pin_info = None
    table_reads = {}
    if (action is None and not analysing and chat_sample is None and not chat_only
            and reshape is None
            and planned is None and FULL_REVIEW["enabled"] and llm.GENERATE != "off"
            and _office_agent_on()):
        review_plan = _review_plan(query, req_scope, access, source_paths, retrieval_query)
    # M1-4: the planner's full reading of a count or total ("Hány kárbejelentés van
    # 2026 Q4-ben, és mennyi az összegük?") read the register's passages and left the
    # sum to the model, which added it up wrong. A table that holds every record is
    # counted by the box instead; otherwise the full reading stays.
    tally = None
    tally_tried = False
    if (deep_call is not None and action is None and APP_MODE == APP_ANALYST
            and REGISTER_TALLY and not analysing and not chat_only and chat_sample is None
            and review_plan is None and reshape is None):
        tally_tried = True
        tally = _register_tally(query, lang, req_scope, access, source_paths)
        if tally is not None and tally["complete"] and tally["info"].get("matching"):
            sys.stderr.write("[adapter] register tally: counted %s instead of a full reading\n"
                             % tally["info"].get("path"))
            deep_call = None
        else:
            tally = None
    office_focus = None
    if analysing:
        # ONE file, read whole: similarity retrieval would only return the parts
        # that match the question. Started as the analyze action (quick action
        # or the citation button) or by the analyst planner.
        target = doc_target or next((str(f) for f in (files or []) if f), "")
        if not target:
            raise RagError(400, {"ok": False,
                                 "error": "analyze requires a source file"})
        contexts, document, deep_note, deep_info = _analyze_document(
            target, req_scope, access, query, lang, cancel_event, stage_callback,
            # A planned analysis runs inside a plain ask, not a heavy job.
            slot=None if action == "analyze" else (job_id or uuid.uuid4().hex, user, drive),
            user=user)
        res = {"debug": {"retrieval": "whole-document"}}
    elif chat_sample is not None:
        contexts, document, deep_note, deep_info = _analyze_document(
            chat_sample, req_scope, access, query, lang, cancel_event, stage_callback,
            slot=(job_id or uuid.uuid4().hex, user, drive), user=user)
        others = [path for path in source_paths if path != chat_sample]
        # Only the sample named: no search (empty source_paths would search the scope).
        searched = rag_post_json("/rag/search_context",
                                 {"corpus_id": corpus_id, "tenant_id": TENANT_ID,
                                  "corpus_ids": list(req_scope.corpus_ids),
                                  "question": retrieval_query, "top_k": top_k,
                                  "max_context_tokens": MAX_CONTEXT_TOKENS,
                                  "source_paths": others, "evidence_chunk_ids": [],
                                  "access": access.as_rag(), "include_debug": True}) \
            if others else {"contexts": []}
        whole = corpus.norm(chat_sample)
        contexts = contexts + [c for c in searched.get("contexts", [])
                               if corpus.norm(c.get("source_path") or "") != whole]
        res = {"debug": {"retrieval": "sample", "sample": chat_sample}}
    elif review_plan is not None:
        contexts, review_note, review_info = _full_review(
            review_plan, lang, req_scope, access, job_id, user, drive, cancel_event,
            stage_callback)
        # The note goes last, as a full reading's does.
        deep_note = [review_note]
        res = {"debug": {"retrieval": "full-review", "basis": review_info["basis"]}}
    elif chat_only:
        contexts = []
    elif deep_call is not None:
        deep_note, contexts, deep_info = _read_all(
            deep_call["args"], query, lang, req_scope, access, job_id or uuid.uuid4().hex,
            user, drive, cancel_event, stage_callback)
    else:
        if action is None and not evidence_ids and _office_agent_on():
            contexts, office_focus = _office_chat_contexts(
                query, retrieval_query, top_k, req_scope, access, source_paths, lang)
            res = {"debug": {"retrieval": "office-focus", **office_focus}}
        else:
            res = rag_post_json("/rag/search_context",
                                {"corpus_id": corpus_id, "tenant_id": TENANT_ID,
                                 "corpus_ids": list(req_scope.corpus_ids),
                                 "question": retrieval_query,
                                 "top_k": max(top_k, len(evidence_ids)),
                                 "max_context_tokens": MAX_CONTEXT_TOKENS,
                                 "source_paths": source_paths,
                                 "evidence_chunk_ids": evidence_ids,
                                 "access": access.as_rag(),
                                 "include_debug": True})
            contexts = res.get("contexts", [])
        if action is None and RECORD_PIN:
            naming = query if retrieval_query == query else "%s\n%s" % (query, retrieval_query)
            contexts, pin_info = _record_pin(naming, contexts, req_scope, access,
                                             source_paths, office_focus)
        if action is None and not evidence_ids:
            # 42/2 (AE2): a small table's passages overlap and miss rows; it is given
            # whole, every row once.
            contexts, given = _whole_tables(contexts, req_scope, access, table_reads)
            if given:
                res.setdefault("debug", {})["whole_tables"] = given
        if action is None and not evidence_ids and LINKED_RECORDS:
            naming = query if retrieval_query == query else "%s\n%s" % (query, retrieval_query)
            contexts, linked_info = _linked_records(naming, contexts, req_scope, access,
                                                    source_paths, office_focus)
            if linked_info and linked_info.get("rows"):
                res.setdefault("debug", {})["linked_records"] = linked_info
    contexts = _visible_contexts(contexts, access)
    if action is None and not source_paths and doc_target is None:
        # Our own earlier outputs and what the drive marks as not a source (AC9)
        # are not sources of a new question, unless the user named or selected
        # one (then `source_paths` is set).
        contexts = [c for c in contexts if not workpack.not_a_source(
            c.get("source_path") or "", OFFICE_TASK["result_folder"], req_scope.drive_roots)
            and not docgen.has_audit(c.get("text"))]
    # X17: the passages of a weighed focus, swapped for the wide search's when the
    # answer from them is "not found".
    focused = list(contexts) if (office_focus or {}).get("basis") == chat_focus.BASIS_FOCUS \
        and reshape is None else None
    if reshape is not None:
        contexts = chat_followup.evidence_first(contexts, reshape["ids"])
    elif action is None and (review_plan is not None or office_focus is not None):
        # X34: two registers (a log beside a system export) compared by the box over
        # every row, first: the passages alone hold a few rows of each.
        compared = _register_compare(
            query if retrieval_query == query else "%s\n%s" % (query, retrieval_query),
            review_plan["files"] if review_plan is not None
            else _focus_tables(contexts, req_scope, access, source_paths),
            req_scope, access,
            dict(table_reads, **((review_plan or {}).get("fetched") or {})))
        if compared is not None:
            contexts = compared["contexts"] + contexts
            res.setdefault("debug", {})["register_compare"] = compared["info"]
            # 42/2 (AE4): a file reading's "not in the excerpts" gives way to the
            # comparison over every row
            contexts, settled = register_compare.settle(contexts)
            if settled:
                res["debug"]["register_compare"]["settled"] = settled
    if (action is None and reshape is None and not chat_only and not analysing
            and chat_sample is None and deep_call is None
            and (cost_margin.asks(query) or unbilled_fees.asks(query))):
        # 43/1 (AE2): the cost of a client's hours and its margin, worked out by the box
        # over every row of the time sheet, after the passages: first, it drew the answer
        # away from the other figures the question asks for (the cap overruns of UC39).
        # 43/2 (AE2): the unbilled surplus too (its hourly items and the quota overruns).
        focus_files = review_plan["files"] if review_plan is not None else \
            _focus_tables(contexts, req_scope, access, source_paths) \
            if office_focus is not None else []
        # The client comes from the question itself: the planned search adds words of its
        # own that can name every client of the time sheet.
        for key, costed in _cost_margin(
                query, contexts, focus_files, req_scope, access,
                dict(table_reads, **((review_plan or {}).get("fetched") or {}))):
            contexts = contexts + costed["contexts"]
            res.setdefault("debug", {})[key] = costed["info"]
    if chat_sample is not None:
        # E32 S7: the approved company fields this caller may see, a source the
        # answer cites (not the background), on this path only.
        company = company_profile.source_context(COMPANY.facts(), _clearance_of(access), lang)
        if company is not None:
            contexts = contexts + [company]
    if own_sources:
        # First: the answer's subject; [#1] is the profile the rule names (llm.profile_rules).
        contexts = own_sources + contexts
    if deep_note:
        # Last, so the passages are [#1]... (the model cited one off with the
        # note first) and the first source card is a document. No path to check.
        contexts = contexts + deep_note
    graph_info = None
    if orchestrated is not None:
        contexts = orchestrated[0] + contexts
        graph_info = orchestrated[1]
        for inv in graph_info.get("investigations") or []:
            # The scope of the table: its export narrows to the same drives.
            inv["drives"] = list(req_scope.drive_roots)
    elif action is None and not chat_only and GRAPH_CHAT and GRAPH.enabled:
        check = _visible(access)
        try:
            facts, graph_info = GRAPH_FACTS.contexts(
                retrieval_query,
                {"corpus_ids": list(req_scope.corpus_ids), "access": access.as_rag()},
                lambda path: req_scope.contains_path(path) and check(path), lang)
            contexts = facts + contexts
            if graph_info.get("namesakes"):
                # Last, as the full reading's note: the passages stay [#1]...
                contexts = contexts + [{
                    "text": "\n".join(graph_info["namesakes"]), "source_path": None,
                    "title": "namesakes", "corpus_id": None, "page_number": None,
                    "chunk_id": None, "score": 1.0, "origin": "search-note"}]
        except graph.GraphError as e:
            # The answer still comes from the documents; the graph is an extra.
            sys.stderr.write("[adapter] graph facts unavailable: %s\n" % e)
    if (action is None and APP_MODE == APP_ANALYST and REGISTER_TALLY and not analysing
            and not chat_only and chat_sample is None and review_plan is None
            and deep_call is None and reshape is None):
        if not tally_tried:
            tally = _register_tally(query, lang, req_scope, access, source_paths)
        if tally is not None and tally["info"].get("matched") is False:
            # No table holds the records: said as a note, last (the passages stay
            # [#1]...), unless the graph counted them over every document.
            tally = None if aggregate.counted_by_graph(graph_info) else tally
            if tally is not None:
                contexts = contexts + tally["contexts"]
        elif tally is not None:
            # The figures over the whole table come first: the answer cites them.
            contexts = tally["contexts"] + contexts
    hits = _context_hits(contexts)
    # The Office AI chat (R-M14): the drives it searched, named in its prompts and
    # in its own "nothing relevant found" answer; R-K9: and the folders of a
    # search narrowed to the files the question points to.
    office_arg = None
    if _office_agent_on():
        office_arg = {"drives": [r.rstrip("/").rsplit("/", 1)[-1]
                                 for r in req_scope.drive_roots]}
        if office_focus and office_focus.get("folders"):
            office_arg["folders"] = list(office_focus["folders"])
    folder_note, folder_info = "", None
    if (office_arg is not None and action is None and not chat_only and reshape is None
            and not analysing and chat_sample is None and not source_paths):
        narrowed = (office_focus or {}).get("basis") == chat_focus.BASIS_FOLDER or (
            review_plan or {}).get("basis") == full_review.BASIS_FOLDER
        try:
            folder_note, folder_info = _folder_notice(
                query, req_scope, access, narrowed,
                lang if lang is not None else llm.ANSWER_LANG)
        except (OSError, ValueError) as e:
            sys.stderr.write("[adapter] folder notice unavailable: %s\n" % e)
            folder_note, folder_info = "", None
    # R-K11: on the hybrid profile, a question about the box, its products, the
    # company or its documents (or a security or product attribute) is answered
    # from the documents only, never filled in from general knowledge.
    gen_profile = profile
    gen_history = history
    office_bound = None
    if office_arg is not None and action is None and profile == "hybrid":
        if reshape is not None:
            office_bound = chat_followup.REASON_FOLLOW_UP
        elif chat_only and chat_followup.sourced(history):
            # A turn about a conversation built on the documents ("summarise what
            # you said"): from the conversation, its figures checked against it.
            office_bound = chat_followup.REASON_CONVERSATION
        else:
            office_bound = office_grounding.reason(
                query if retrieval_query == query else "%s\n%s" % (query, retrieval_query),
                _office_own_names(),
                pointed=bool(source_paths) or (office_focus or {}).get("basis") in (
                    chat_focus.BASIS_NAMED, chat_focus.BASIS_CODE, chat_focus.BASIS_FOLDER))
            if not office_bound and own_sources:
                # X29: "Hol van a telephelyünk?", "Ki vagyok én?" are answered from the
                # profile passage, never from general knowledge (nor marked as such).
                office_bound = office_grounding.REASON_OWN
        if office_bound:
            gen_profile = "grounded"
            if office_bound != chat_followup.REASON_CONVERSATION:
                gen_history = office_grounding.sourced_history(history)
    timings["retrieval"] = round(time.time() - retrieving, 1)
    generating = time.time()
    spelling.reset()

    def generate_answer(passages):
        text, label = llm.generate(query, passages, lang=lang, history=gen_history,
                            task=action or ("analyze" if analysing else (
                                "sample" if chat_sample is not None else (
                                    "review" if review_plan is not None else None))),
                            params=params,
                            num_ctx=ANALYZE_NUM_CTX if analysing or chat_sample
                            or deep_call is not None or review_plan is not None
                            else None,
                            chat_only=chat_only, agent=agent,
                            cancel_event=cancel_event,
                            progress_callback=progress_callback,
                            **({"office": office_arg} if office_arg is not None else {}),
                            **({"sample": chat_sample} if chat_sample else {}),
                            **({"profile": gen_profile} if gen_profile == "hybrid" else {}))
        # X41: "[#1, #3]" counts as the two sources it names in every check below;
        # X45: a marker never splits a number from its ending or sticks to its digits;
        # 34/6: "([#1], [#2])" reads "(, )" on the screen; test 10 (Z8): "a [#2] csak"
        # reads "a csak" once the marker is a superscript or dropped.
        return office_grounding.place_citations(office_grounding.noun_citations(
            office_grounding.bare_citations(office_grounding.split_citations(text)),
            lang)), label
    answer, backend = generate_answer(contexts)
    if not (answer or "").strip():
        table_fallback = _record_table_answer_fallback(contexts)
        if table_fallback:
            answer = table_fallback
            backend = (backend or "unavailable") + " (record-table fallback)"
    # 40/3 (AC3): a second whole answer only while the first left room for it; the
    # first one's time (its checks included) past the checks' budget keeps its answer.
    # 42/1 (AE1): the wide search and the second answer share what is left of that
    # budget; one that does not fit or fails keeps the first answer
    widen_until = time.monotonic() + llm.check_budget() - (time.time() - generating)
    if (focused is not None and office_arg is not None
            and widen_until - time.monotonic() > gpu_gate.MIN_CALL_SECONDS
            and _focus_unanswered(answer, contexts, lang, office_arg)):
        # X17: the weighed focus is a guess; its "not found" is asked once more over
        # the caller's whole scope (the same search, ACL and access), and the box then
        # says it searched there, not in the guessed folders.
        try:
            wide, wide_info = _office_widened(
                retrieval_query, top_k, req_scope, access, lang, deadline=widen_until,
                alternates=(office_focus.get("cross_lingual") or {}).get("alternates"))
        except Exception as e:  # noqa: BLE001 -- the focus's answer stays
            sys.stderr.write("[adapter] office chat: wide search skipped, the focus's answer "
                             "stays (%s: %s)\n" % (type(e).__name__, e))
            wide, wide_info = [], None
        narrowed = list(office_focus.get("folders") or [])
        if wide and [c.get("chunk_id") for c in wide] != [c.get("chunk_id") for c in focused]:
            left = widen_until - time.monotonic()
            folders = office_arg.pop("folders", None)
            second, second_backend = None, "skipped"
            if left > gpu_gate.MIN_CALL_SECONDS:
                wide_contexts = _swap_contexts(contexts, focused, wide)
                spelling.reset()
                with gpu_gate.within(left):
                    second, second_backend = generate_answer(wide_contexts)
            if (second or "").strip() and not str(second_backend or "").startswith(
                    ("error", "unavailable")):
                sys.stderr.write("[adapter] office chat: focus %s not found, widened to the "
                                 "scope\n" % (narrowed,))
                contexts = wide_contexts
                hits = _context_hits(contexts)
                office_focus = dict(wide_info, narrowed=narrowed)
                res = {"debug": {"retrieval": "office-focus", **office_focus}}
                answer, backend = second, (second_backend or "") + " (focus widened)"
            else:
                sys.stderr.write("[adapter] office chat: focus %s not found, the widened "
                                 "answer did not fit its %.0f s (%s); the focus's answer "
                                 "stays\n" % (narrowed, max(left, 0), second_backend))
                if folders is not None:
                    office_arg["folders"] = folders
        elif wide:
            # X39: the whole scope's search holds the same passages: it was searched
            # there, so the box's not-found text names the drive, not the folder.
            boxed = llm.office_not_found(lang if lang is not None else llm.ANSWER_LANG,
                                         office_arg["drives"], office_arg.get("folders"))
            office_focus = dict(wide_info, narrowed=narrowed)
            res = {"debug": {"retrieval": "office-focus", **office_focus}}
            office_arg.pop("folders", None)
            if (answer or "").strip() == boxed:
                answer = llm.office_not_found(lang if lang is not None else llm.ANSWER_LANG,
                                              office_arg["drives"])
    if own_sources and answer:
        guarded_answer = _profile_guard(answer, query, contexts, own_sources, lang, office_arg)
        if guarded_answer is not None:
            sys.stderr.write("[adapter] own profile: answer replaced from the profile %r\n"
                             % answer[:200])
            answer = guarded_answer
            backend = (backend or "") + " (answered from the profile)"
    timings["generate"] = round(time.time() - generating, 1)
    if spelling.last():
        # the spelling guard's share of "generate" (its correction call included)
        timings["spelling"] = spelling.last().get("seconds")
    if answer:
        # Q10: the "Adatkontroll & Audit Info" footer is the box's, added below; one the
        # model wrote itself (copied from an earlier saved answer) goes, so it reaches
        # neither the history nor a saved document.
        answer = docgen.drop_audit(answer)
    breakdown_note = ""
    if answer and tally is not None and tally["info"].get("breakdowns"):
        # X30: a breakdown the answer gives (by claim type) is held to the box's own
        # per-group figures over the whole table; a wrong one goes, the box's is said.
        answer, broken = register_tally.check_answer(answer, tally["info"])
        if broken:
            sys.stderr.write("[adapter] register tally: breakdown by %s corrected\n" % broken)
            breakdown_note = register_tally.breakdown_note(
                aggregate.LANG_CODES.get(lang or llm.detect_lang(query) or "")
                or DEFAULT_LANG_CODE, tally["info"], broken)
            backend = (backend or "") + " (breakdown corrected)"
            if not answer.strip():
                answer, breakdown_note = breakdown_note, ""
    office_lang = lang if lang is not None else llm.ANSWER_LANG
    office_text = (llm.office_not_found(office_lang, office_arg["drives"],
                                        office_arg.get("folders"))
                   if office_arg is not None else None)
    office_general = False
    office_figures = []
    calc_figures = []
    pruned_count = 0
    withheld_text = None
    withheld_refs = set()
    if office_arg is not None and action is None and gen_profile == "hybrid" and answer:
        cited = set(re.findall(r"\[#(\d+)\]", answer)) & {
            str(position) for position in range(1, len(contexts) + 1)}
        if not cited and office_grounding.admits_missing(answer):
            # R-K11: the model took it for a document question the passages do not
            # cover: no general-knowledge fill, the box says where it searched.
            sys.stderr.write("[adapter] office chat: unsourced hybrid answer replaced\n")
            answer = office_text
            backend = (backend or "") + " (unsourced answer replaced)"
        elif not cited and not office_grounding.drawn_from(
                answer, [context.get("text") for context in contexts
                         if context.get("origin") not in ("graph-note", "search-note")],
                query):
            office_general = True
            # Test 5 (Q3): its own amounts and percentages are said to be unchecked.
            office_figures = office_grounding.unsourced_figures(answer, [query] + [
                text for context in contexts
                for text in (context.get("text"), context.get("source_path"))] + [
                turn.get("content") for turn in history or []
                if turn.get("role") == "assistant"])
            if office_figures:
                backend = (backend or "") + " (unsourced figures noted)"
        else:
            if not cited:
                # X41: uncited, but its words are the passages': not general knowledge.
                backend = (backend or "") + " (uncited, drawn from the passages)"
            # Test 5 (Q3): an answer built on the documents is held to their figures, as
            # on the grounded path.
            check = confidence.score(contexts, answer, question=query, history=history)
            pruned = confidence.prune(answer, contexts, query, history) \
                if check["suppress"] and action is None else None
            if pruned:
                # AK12 (test 21): a text question loses the sentences with unbacked
                # figures, not the whole answer
                sys.stderr.write("[adapter] hybrid: %d sentence(s) with unbacked figures "
                                 "removed: ungrounded=%s\n" % (
                                     pruned[1], (check["components"].get("context_adherence")
                                                 or {}).get("ungrounded")))
                answer, pruned_count = pruned
                backend = (backend or "") + " (unbacked sentences removed)"
                check = confidence.score(contexts, answer, question=query, history=history)
            if check["suppress"]:
                bad = (check["components"].get("context_adherence") or {}).get("ungrounded")
                sys.stderr.write("[adapter] suppress (hybrid): ungrounded=%s answer=%r\n"
                                 % (bad, answer[:400]))
                # X48 (UC13), 40/2 (AC2): why, and the task suggestion -- never a bare
                # refusal, nor source rows in the answer's place; the passages the
                # withheld answer cited stay among the sources
                withheld_refs = set(re.findall(r"\[#(\d+)\]", answer))
                answer = confidence.withheld(
                    office_lang, answer, contexts, bad or (),
                    llm.task_button(office_lang)) or confidence.standard_refusal(lang)
                withheld_text = answer
                backend = (backend or "") + " (suppressed: ungrounded numbers)"
            else:
                calc_figures = confidence.unchecked_figures(check["components"])
    office_hint = None
    if office_arg is not None and action is None and answer:
        # R-K9: the files are on the drive: a request to upload, attach or paste
        # one goes, and the box says where it searched and what to do instead.
        cleaned, removed = llm.strip_upload_requests(answer)
        if removed and _scope_readable(req_scope, access):
            sys.stderr.write("[adapter] office chat: %d upload request(s) removed\n" % removed)
            if cleaned.strip():
                answer = cleaned
                office_hint = llm.office_hint(office_lang, office_arg["drives"],
                                              office_arg.get("folders"))
            else:
                answer = office_text
            backend = (backend or "") + " (upload request removed)"
    degenerate = (analysing and contexts and answer is not None
                  and len(answer.strip()) < ANALYZE_MIN_ANSWER_CHARS)
    if degenerate:
        sys.stderr.write("[adapter] analyze: generation starved (%d chars, %s/%s chunks) %r\n"
                         % (len(answer.strip()), document.get("chunks_used"),
                            document.get("chunks_total"), answer[:200]))
        answer = _analyze_too_large_message(document, lang)
        backend = (backend or "") + " (did not fit the context window)"
    # The box's own not-found text names drives and folders ("03_Medtech"): no
    # claim of the model to check against the passages.
    scored = None if office_text is not None and (answer or "").strip() == office_text \
        else answer
    conf = confidence.score(contexts, scored, question=query, history=history,
                            conversational=chat_only) if gen_profile == "grounded" else None
    pruned = confidence.prune(scored, contexts, query, history) \
        if scored and conf and conf["suppress"] and action is None and not chat_only else None
    if pruned:
        # AK12 (test 21): a text question loses the sentences with unbacked figures, not
        # the whole answer; marked under it and never green
        sys.stderr.write("[adapter] %d sentence(s) with unbacked figures removed: "
                         "ungrounded=%s\n" % (pruned[1], (conf["components"].get(
                             "context_adherence") or {}).get("ungrounded")))
        answer, pruned_count = pruned
        scored = answer
        backend = (backend or "") + " (unbacked sentences removed)"
        conf = confidence.score(contexts, scored, question=query, history=history)
    if pruned_count and conf is not None and not conf["suppress"]:
        conf["score"] = min(conf["score"], 84)
        if conf["band"] == confidence.GREEN:
            conf["band"] = confidence.AMBER
        conf["degraded"] = list(conf.get("degraded") or []) + ["unbacked_removed"]
    if scored and conf and conf["suppress"]:
        # Spec: detected hallucination (ungrounded figure) -> the defensive
        # standard response replaces the fabricated text.
        bad = (conf["components"].get("context_adherence") or {}).get("ungrounded")
        sys.stderr.write("[adapter] suppress (action=%s): ungrounded=%s answer=%r\n"
                         % (action, bad, (answer or "")[:400]))
        withheld_text = confidence.withheld(
            office_lang, answer, contexts, bad or (),
            llm.task_button(office_lang)) if office_arg is not None and action is None \
            else None
        answer = withheld_text or confidence.standard_refusal(lang)
        backend = (backend or "") + " (suppressed: ungrounded numbers)"
    elif scored and conf:
        calc_figures = confidence.unchecked_figures(conf["components"])
    if calc_figures:
        # X1 (test 8): a calculation the box could not check is marked, not replaced.
        backend = (backend or "") + " (unchecked calculation noted)"
    guarded = [key for label, key in ((llm.FOREIGN_LABEL, "foreign_script"),
                                      (llm.CUT_LABEL, "cut_answer"),
                                      ("(breakdown corrected)", "breakdown_corrected"))
               if label in (backend or "")]
    if guarded and conf is not None and answer and not conf["suppress"]:
        # Marked foreign text or an answer cut at the token budget: never green.
        conf["score"] = min(conf["score"], 84)
        if conf["band"] == confidence.GREEN:
            conf["band"] = confidence.AMBER
        conf["degraded"] = list(conf.get("degraded") or []) + guarded
    if not (answer or "").strip():
        # Generation produced nothing (model off, unreachable, or the reasoning
        # budget ran out). The score only measures retrieval, so leaving it as
        # is would render an empty card wearing a green badge.
        answer = _generation_incomplete_message(lang)
        if conf is not None:
            conf["score"] = 0
            conf["band"] = "red"
    # A count or total from the few passages a search returned is not the
    # count over the documents: said under the answer, never green.
    not_answers = {llm.refusal(lang), confidence.standard_refusal(lang),
                   _generation_incomplete_message(lang)}
    if office_arg is not None:
        not_answers.add(llm.office_not_found(lang, office_arg["drives"],
                                             office_arg.get("folders")))
        not_answers.add(office_text)
    if withheld_text:
        not_answers.add(withheld_text)
    counting_note = None
    if (action is None and not analysing and deep_call is None and review_plan is None
            and not chat_only
            and (answer or "").strip() not in not_answers
            and aggregate.asks_for_count(query)
            and aggregate.aggregates(query, answer)
            and not (pin_info is not None and pin_info.get("complete"))
            and not (tally is not None and tally["complete"])
            and not aggregate.counted_by_graph(orchestrated[1] if orchestrated else None)):
        counting_note = aggregate.partial_note(contexts, lang)
        if counting_note and conf is not None:
            conf["score"] = min(conf["score"], 84)
            if conf["band"] == confidence.GREEN:
                conf["band"] = confidence.AMBER
            conf["degraded"] = list(conf.get("degraded") or []) + ["partial_count"]
    # 22/4: a passage the answer was written from holds text addressed to an AI: said
    # under the answer (the prompt already keeps it data), never green.
    instructed = [] if chat_only else [
        context.get("source_path") or context.get("title") for context in contexts or []
        if context.get("origin") not in ("graph-note", "search-note") + llm.PROFILE_ORIGINS
        and source_instruction.holds(context.get("text"))]
    instruction_note = source_instruction.note(
        lang or llm.detect_lang(query) or DEFAULT_LANG_CODE, instructed) if instructed else ""
    if instruction_note and conf is not None and answer and not conf["suppress"]:
        conf["score"] = min(conf["score"], 84)
        if conf["band"] == confidence.GREEN:
            conf["band"] = confidence.AMBER
        conf["degraded"] = list(conf.get("degraded") or []) + ["source_instruction"]
    # Test 6 (V8): "nem volt SLA-sértés" that no passage states: the answer stays (it may
    # rest on complete data), the box says it did not check that, and it is never green.
    negatives = negative_claim.unsupported(answer, [
        context.get("text") for context in contexts or []]) if (
        office_arg is not None and action is None and not chat_only
        and (answer or "").strip() not in not_answers) else []
    negative_note = negative_claim.note(
        office_lang, negatives, llm.task_button(office_lang)) if negatives else ""
    if negatives:
        backend = (backend or "") + " (unsupported negative claim noted)"
        if conf is not None and not conf["suppress"]:
            conf["score"] = min(conf["score"], 84)
            if conf["band"] == confidence.GREEN:
                conf["band"] = confidence.AMBER
            conf["degraded"] = list(conf.get("degraded") or []) + ["negative_claim"]
    _, citations = llm.build_context(contexts)
    # 51/2 (AI21): a marker of the box's own note (the full review's coverage, a graph
    # note) has no source to show: "[#11]" stood alone under the answer
    valid_refs = office_grounding.sourced_refs(citations)
    if answer:
        answer = office_grounding.drop_markers(
            office_grounding.hash_markers(answer, len(citations)), valid_refs)
    if gen_profile == "hybrid" and answer:
        answer = office_grounding.bare_citations(answer)
        used_refs = set(re.findall(r"\[#(\d+)\]", answer))
        if withheld_text and answer == withheld_text:
            used_refs = withheld_refs & valid_refs
        if used_refs:
            used_refs |= set(office_grounding.figure_refs(
                answer, [context.get("text") for context in contexts or []], used_refs))
        citations = [citation for citation in citations
                     if str(citation["ref"]) in used_refs & valid_refs]
    elif answer and office_arg is not None and gen_profile == "grounded":
        # 54/12 (AL17, demo 02): the Office answer's source list holds the passages it cites,
        # not every file the search brought (the reseller pack beside the demo folder);
        # an answer citing none keeps the whole list; a profile is no file and stays, a
        # figure of an uncited passage keeps that passage.
        used_refs = {number for group in re.findall(r"\[[^\]\n]*#\d+[^\]\n]*\]", answer)
                     for number in re.findall(r"#(\d+)", group)} & valid_refs
        if used_refs:
            used_refs |= set(office_grounding.figure_refs(
                answer, [context.get("text") for context in contexts or []], used_refs))
            citations = [citation for citation in citations
                         if str(citation["ref"]) in used_refs
                         or citation.get("origin") in llm.PROFILE_ORIGINS]
    # Only completed exchanges go into the conversation memory (an empty answer
    # from a disabled/unreachable model is not a turn worth remembering). The
    # history stays footer-free so audit blocks never leak into later prompts.
    if answer:
        cited = set(re.findall(r"\[#(\d+)\]", answer))
        sources = [{"chunk_id": context["chunk_id"], "corpus_id": context.get("corpus_id"),
                    "source_path": context.get("source_path")}
                   for position, context in enumerate(contexts, 1)
                   if str(position) in cited and context.get("chunk_id")]
        stored = SESSIONS.record(user, session_scope, query, answer, sources=sources,
                                 conversation_id=conversation_id)
        if stored == 1:
            _title_thread(user, session_scope, conversation_id, query, answer, lang)
    # Spec (C6): mandatory "Adatkontroll & Audit Info" footer + audit id on
    # every displayed output; band message (+ degraded metrics on amber).
    aid = confidence.audit_id(user, drive, query, answer or "")
    display = answer
    if answer and not degenerate and document and document.get("truncated"):
        display = answer + "\n\n" + _analyze_truncation_note(document, lang)
    if display and orchestrated is not None and orchestrated[1].get("caveat"):
        display = display + "\n\n" + "\n".join(
            ("> " + line) if line else ">" for line in orchestrated[1]["caveat"].split("\n"))
    claim_note = orchestrator.partial_claim_note(
        answer, orchestrated[1], lang if lang is not None else llm.ANSWER_LANG) \
        if display and orchestrated is not None else None
    if claim_note:
        # B1 (Q10): "each only one" drawn from a cut table, whatever the prompt said.
        display = display + "\n\n> " + claim_note
    budget_note = orchestrator.budget_note(
        orchestrated[1] if orchestrated is not None else {"stop": "out_of_time"},
        lang if lang is not None else llm.ANSWER_LANG) \
        if display and (orchestrated is not None or plan_timed_out) else None
    if budget_note:
        # 54/1 (AL1): an honest partial answer: the analysis ran out of its time
        display = display + "\n\n> " + budget_note
    if display and orchestrated is None and graph_info and graph_info.get("namesakes"):
        # Two people of one name must not read as one, whatever the model wrote.
        display = display + "\n\n" + "\n".join("> " + line for line in graph_info["namesakes"])
    if display and deep_note:
        # What the full reading covered (or could not), as is.
        display = display + "\n\n" + "\n".join(
            "> " + line for line in deep_note[0]["text"].split("\n") if line.strip())
    if display and counting_note:
        display = display + "\n\n> " + counting_note
    if display and breakdown_note:
        display = display + "\n\n" + "\n".join(
            "> " + line for line in breakdown_note.split("\n"))
    if display and instruction_note:
        display = display + "\n\n> " + instruction_note
    if display and negative_note:
        display = display + "\n\n> " + negative_note
    if display and pruned_count:
        display = display + "\n\n> " + confidence.pruned_note(office_lang, pruned_count)
    if display and calc_figures:
        display = display + "\n\n> " + confidence.calculation_note(
            office_lang, calc_figures,
            llm.task_button(office_lang) if office_arg is not None else None)
    if display and office_hint:
        display = display + "\n\n> " + office_hint
    if display and folder_note:
        display = display + "\n\n> " + folder_note
    if display and office_general and (answer or "").strip() != (office_text or "").strip():
        # R-K11: general knowledge, said as such under the answer.
        display = display + "\n\n> " + office_grounding.general_note(office_lang)
        if office_figures:
            display = display + "\n\n> " + office_grounding.figures_note(
                office_lang, office_figures, llm.task_button(office_lang))
    # .51 (P1): the temperature and seed of the answer's model calls, and any at another one
    sampling = llm.sampling_summary(llm.recorded() or [])
    if display:
        display = display + "\n\n" + (confidence.footer(conf, citations, aid, lang)
                if conf is not None else
                "---\n**Adatkontroll & Audit Info**\n* Profile: hybrid\n* Audit ID: " + aid) \
            + "\n* " + llm.sampling_line(sampling)
    result = {"ok": True, "drive": corpus.norm(drive), "user": user,
              "corpus_id": corpus_id, "answer": display, "backend": backend,
              "action": action, "profile": profile, "audit_id": aid,
              "sampling": sampling,
              "agent": (agent or "").strip().lower() or llm.DEFAULT_AGENT,
              "confidence": {"score": conf["score"], "band": conf["band"],
                             "message": confidence.band_message(conf["band"], lang),
                             "degraded": conf.get("degraded") or [],
                             "audit_id": aid,
                             "components": conf["components"]} if conf is not None else None,
              "citations": citations, "hits": hits}
    if action != "analyze" and not chat_only:
        result["retrieval_debug"] = res.get("debug", {}) if deep_call is None else {
            "retrieval": "full-reading"}
        result["source_paths"] = source_paths
        result["evidence_chunk_ids"] = evidence_ids
    if params:
        result["params"] = params
    if retrieval_query != query:
        # The rewritten standalone question that actually hit the retrieval —
        # visible so a bad rewrite is diagnosable from the response alone.
        result["retrieval_query"] = retrieval_query
    if document is not None:
        result["document"] = document
    if chat_sample is not None:
        result["sample"] = chat_sample
    if tally is not None:
        result["register_tally"] = tally["info"]
    if pin_info is not None:
        result["record_pin"] = pin_info
    if graph_info is not None:
        result["graph"] = graph_info
    if orchestrated is not None and PROACTIVE:
        # Proactive chat: what to ask next, what the box noticed (no model call).
        try:
            # A question without a language signal: the answer is in the user's;
            # with no signal at all, the box's default language.
            code = orchestrator.LANG_CODES.get(lang or llm.detect_lang(answer or "")) \
                or DEFAULT_LANG_CODE
            result["suggestions"] = proactive.suggestions(run, query, turns=len(history),
                                                          code=code)
            result["observations"] = proactive.observations(
                run, query, code=code, cited=[c.get("path") for c in result.get("citations") or []])
        except Exception as e:  # noqa: BLE001 -- advisory, never fails the answer
            sys.stderr.write("[adapter] proactive: %s\n" % e)
    if deep_info is not None:
        result["deep"] = deep_info
    if review_info is not None:
        result["full_review"] = review_info
        timings["review_queue"] = review_info.get("queued_seconds")
        timings["review"] = review_info.get("seconds")
        timings["review_calls"] = review_info.get("calls")
    timings["total"] = round(time.time() - started, 1)
    result["timings"] = timings
    result["run_trace"] = _chat_trace(hits)
    sys.stderr.write("[adapter] turn timings: %s; %s\n" % (
        " ".join("%s=%s" % item for item in sorted(timings.items())), backend))
    sys.stderr.write("[adapter] turn trace %s: run=%s hits=%s(%d) calls=%s\n" % (
        aid, result["run_trace"]["run"], result["run_trace"]["hits"], len(hits),
        " ".join("%s>%s" % (call[0], call[1] or "-") for call in result["run_trace"]["calls"])
        or "-"))
    if office_focus is not None:
        result["office_focus"] = office_focus
    if folder_info:
        result["folder_reading"] = folder_info
    if office_bound:
        # R-K11: why a hybrid chat question was answered from the documents only.
        result["office_source_bound"] = office_bound
    if reshape is not None:
        # Q10: the previous answer's passages this follow-up was answered from.
        result["follow_up_sources"] = len(reshape["ids"])
    if office_general and (answer or "").strip() != (office_text or "").strip():
        result["office_general"] = True
    if instruction_note:
        result["source_instructions"] = sorted(set(str(name) for name in instructed))
    if negatives:
        result["office_negative_claims"] = negatives
    if office_arg is not None and action is None and (
            office_hint is not None or (answer or "").strip() in (
                office_text, llm.office_not_found(lang, office_arg["drives"],
                                                  office_arg.get("folders")))):
        # R-K9: nothing relevant found, or an upload request taken out: the task
        # (which reads the complete files) is offered under the answer.
        result["office_weak"] = True
    if conversation_id:
        result["conversation_id"] = conversation_id
    guarded = _output_guard(backend)
    if guarded:
        # AK9: the answer repeated the box's instructions (asked again, or withheld)
        result["output_guard"] = guarded
        sys.stderr.write("[adapter] output guard %s: %s (user %s)\n" % (aid, guarded, user))
    # Keep the trace so a later /ui/feedback rating can be stored WITH what the
    # box actually retrieved and answered (audit id = the join key).
    TRACES.put(aid, {
        "ts": time.time(), "user": user, "drive": corpus.norm(drive),
        "corpus_id": corpus_id, "scope": req_scope.as_dict(), "action": action,
        "agent": result["agent"], "lang": lang, "profile": profile,
        "question": query,
        "retrieval_query": retrieval_query if retrieval_query != query else None,
        "answer": answer, "backend": backend,
        "confidence": result["confidence"], "sampling": sampling,
        "citations": citations, "hits": hits,
    })
    return result


def _clarify_result(user, drive, query, question, req_scope, session_scope, profile,
                    conversation_id, agent, lang):
    """The orchestrator asks the user back instead of answering. The question is
    stored as the assistant's turn, so the next message is read as the reply."""
    stored = SESSIONS.record(user, session_scope, query, question,
                             conversation_id=conversation_id, clarify=True)
    if stored == 1:
        _title_thread(user, session_scope, conversation_id, query, question, lang)
    aid = confidence.audit_id(user, drive, query, question)
    result = {"ok": True, "drive": corpus.norm(drive), "user": user,
              "corpus_id": req_scope.corpus_id,
              "answer": "%s\n\n---\n**Adatkontroll & Audit Info**\n* Profile: %s\n* Audit ID: %s"
                        % (question, profile, aid),
              "backend": "orchestrator (clarify)", "action": None, "profile": profile,
              "audit_id": aid, "agent": (agent or "").strip().lower() or llm.DEFAULT_AGENT,
              "confidence": None, "citations": [], "hits": [], "clarify": True}
    if conversation_id:
        result["conversation_id"] = conversation_id
    TRACES.put(aid, {"ts": time.time(), "user": user, "drive": corpus.norm(drive),
                     "corpus_id": req_scope.corpus_id, "scope": req_scope.as_dict(),
                     "action": None, "agent": result["agent"], "lang": lang,
                     "profile": profile, "question": query, "answer": question,
                     "backend": result["backend"], "confidence": None,
                     "citations": [], "hits": []})
    return result


def _title_thread(user, session_scope, conversation_id, question, answer, lang):
    """Name a thread after its first exchange. The deterministic fallback is
    already stored by record(); the model's version replaces it from a daemon
    thread so the answer is never delayed by it (chat-priority, no queue)."""
    if not llm.TITLES:
        return

    def work():
        try:
            made = llm.title(question, answer, lang)
            if made:
                SESSIONS.set_title(user, session_scope, conversation_id, made, source="auto")
        except Exception as e:  # noqa: BLE001
            sys.stderr.write("[adapter] conversation title failed: %s\n" % e)

    threading.Thread(target=work, daemon=True).start()


def _job_worker(job_id, user, drive, *args, **kwargs):
    """Run one job; while its model calls wait for their turn at the machine GPU gate, the job
    record says where (gpu_wait, 35/5 M1-4), so the UI's poll can show it."""
    def report(state):
        JOBS.update(user, drive, job_id, gpu_wait=state)
    with gpu_gate.report_wait(report):
        return _run_job(job_id, user, drive, *args, **kwargs)


def _run_job(job_id, user, drive, query, top_k, lang, action=None, mode=None,
             files=None, params=None, agent=None, history_snapshot=None,
             cancel_event=None):
    # A lifecycle lock may arrive while the job waits in the queue.
    if _user_locked(user):
        JOBS.finish(user, drive, job_id, 499, {"ok": False, "error": "user access locked"})
        return
    if JOBS.start(user, drive, job_id) is None:
        return
    job = JOBS.get(user, drive, job_id) or {}
    # The request headers are long gone by the time a queued job runs, so the
    # scope travels with the job record instead of being re-derived.
    req_scope = scope.rebuild(drive, (job.get("request") or {}).get("scope_drives"))
    # Like the scope, the access context is the one of the submitting request;
    # a record without one (older build) gets the fail-closed minimum.
    access = (acl.Access.from_dict((job.get("request") or {}).get("access"))
              or ACL.access_for(user, None, None))
    progress = lambda chars, tokens: JOBS.progress(user, drive, job_id, chars, tokens)
    stage = lambda phase, done, total: JOBS.stage(user, drive, job_id, phase, done, total)
    request = job.get("request") or {}
    decision, record = None, None
    recognition = None
    task_mode = request.get("office_mode") == OFFICE_MODE_TASK
    # R-K3: "how many PDFs are there", "list the files": the inventory answers in
    # chat mode, over the whole selection and without a model; no task is offered.
    inventory = office_inventory.ask(query) \
        if action is None and not task_mode and _office_agent_on() else None
    if request.get("suggest") and action is None and _office_agent_on() and inventory is None:
        # E30 A8b: is this chat message a task? Never in the way of the answer.
        # In task mode the user said so: no recognition, the proposal is the turn.
        recognising = time.time()
        try:
            decision, record = _suggest(user, drive, query, req_scope, access,
                                        request.get("conversation_id") or None, files,
                                        force=task_mode)
        except Exception as e:  # noqa: BLE001
            sys.stderr.write("[adapter] task recognition failed: %s: %s\n"
                             % (type(e).__name__, e))
            decision, record = None, None
        recognition = round(time.time() - recognising, 1)
    log_kind = action or "ask"
    try:
        listed = None
        if inventory is not None:
            listed = _inventory_turn(
                user, drive, query, inventory, lang, req_scope, access, files,
                request.get("profile", "grounded"), request.get("conversation_id") or None,
                request.get("thread_scope"), agent)
        if listed is not None:
            code, payload = 200, listed
        elif record is not None and task_mode:
            log_kind = "task:suggest"
            code, payload = 200, _proposal_turn(
                user, drive, query, lang, req_scope, request.get("profile", "grounded"),
                request.get("conversation_id") or None, request.get("thread_scope"),
                agent, record)
        else:
            code, payload = 200, _answer(user, drive, query, top_k, lang, action,
                                         mode, files, params, agent, history_snapshot,
                                         cancel_event, progress, req_scope,
                                         request.get("profile", "grounded"),
                                         request.get("conversation_id") or None,
                                         access=access, job_id=job_id, stage_callback=stage,
                                         thread_scope=request.get("thread_scope"))
            if recognition is not None and isinstance(payload, dict) \
                    and isinstance(payload.get("timings"), dict):
                # V6: the task recognition (a model call on a cue) runs before the answer.
                payload["timings"]["recognition"] = recognition
                if recognition >= 1:
                    sys.stderr.write("[adapter] task recognition took %ss (%s)\n"
                                     % (recognition, (decision or {}).get("by")))
            # Chat mode (R-M3): the answer always comes; a task or an unsure
            # message gets the offer under it, a task with its proposal ready.
            if (decision or {}).get("kind") in (office_suggest.TASK, office_suggest.UNCERTAIN) \
                    and isinstance(payload, dict) and payload.get("ok"):
                payload["office_offer"] = {
                    "kind": decision["kind"], "by": decision["by"],
                    "text": office_suggest.text("offer", lang or llm.detect_lang(query))}
                if record is not None:
                    payload["office_offer"]["proposal"] = office_suggest.view(record)
                    conversation_id = request.get("conversation_id") or None
                    if conversation_id:
                        link_scope = request.get("thread_scope") or chat_policy.history_scope(
                            req_scope.session_scope, request.get("profile", "grounded"))
                        SESSIONS.link_proposal(user, link_scope, query, record["proposal_id"],
                                               conversation_id)
            # R-M5: a full review that could not read every file offers the task
            # (it reads them all), unless the user has just turned the offer down.
            review = payload.get("full_review") if isinstance(payload, dict) else None
            if (review and review.get("offer") and payload.get("ok")
                    and "office_offer" not in payload and request.get("suggest")):
                payload["office_offer"] = {
                    "kind": office_suggest.UNCERTAIN, "by": "full_review",
                    "text": office_suggest.text("offer", lang or llm.detect_lang(query))}
            # R-K9: the search found nothing relevant (or the answer asked for an
            # upload): the task reads the complete files; not after a "Dismiss".
            if (isinstance(payload, dict) and payload.get("office_weak") and payload.get("ok")
                    and "office_offer" not in payload and request.get("suggest")):
                payload["office_offer"] = {
                    "kind": office_suggest.UNCERTAIN, "by": "not_found",
                    "text": office_suggest.text("offer", lang or llm.detect_lang(query))}
    except llm.GenerationCancelled as e:
        code, payload = 499, {"ok": False, "error": str(e)}
    except RagError as e:
        code, payload = e.status, _chat_rag_error(e, lang, query)
    except Exception as e:  # noqa: BLE001
        # AL1: the details go to the log, the user gets a code the UI words (no raw
        # exception text), as for a task (Q6)
        sys.stderr.write("[adapter] job %s failed: %s\n" % (job_id, "".join(
            traceback.format_exception(type(e), e, e.__traceback__)).rstrip()))
        code, payload = 500, {"ok": False, "error": "internal_error",
                              "message": "the answer stopped on an internal error"}
    summary = dict(_answer_summary(payload if isinstance(payload, dict) else {}), status=code)
    if decision is not None:
        summary["task_recognition"] = _suggest_summary(decision, record)
    if isinstance(payload, dict) and payload.get("inventory"):
        summary["inventory"] = {key: payload["inventory"].get(key)
                                for key in ("files", "skipped", "types")}
    if not _log_query(user, drive, req_scope, log_kind, request.get("purpose") or {},
                      query, summary, access=access) and code == 200:
        code, payload = 503, {"ok": False, "error": "query log unavailable"}
    JOBS.finish(user, drive, job_id, code, payload)


HEAVY_SCHEDULER = scheduler.HeavyScheduler(
    _job_worker, max_queued_per_user=JOB_QUEUE_MAX, workers=HEAVY_WORKERS)


# -- questions from a drive's documents (E34 F3b, doc_questions.py) ---------------
DOC_QUESTIONS_SETTINGS = doc_questions.settings()
DOC_QUESTIONS = doc_questions.Store.from_env()
DOC_QUESTIONS_DUE = doc_questions.Debouncer(DOC_QUESTIONS_SETTINGS["quiet_seconds"])
# The heavy scheduler's "user" of these jobs (its queue cap throttles a burst).
DOC_QUESTIONS_USER = "~doc-questions"
DOC_QUESTIONS_TICK = 30


def _doc_questions_touch(path):
    """An index event under `path`: its drive's questions are made again once quiet."""
    if not DOC_QUESTIONS_SETTINGS["enabled"]:
        return
    root = corpus.drive_root_of_path(path or "")
    if root:
        DOC_QUESTIONS_DUE.touch(root)


def _open_to_drive(path, cache=None):
    """Whether EVERY user who may reach the drive sees `path`: what a question
    drawn from it may name. The baseline caller holds only `everyone`, the box's
    default (lowest) clearance and no known membership; on top of that no deny of
    any principal (a user deny hides it from that user). Protected records never."""
    if not path or "/~protected/" in path:
        return False
    baseline = ACL.access_for(None, None, None)
    if not baseline.enforced:
        return True
    effective = ACL.effective(path, MIRROR.acl_of, cache)
    return not effective.deny and acl.decide(effective, baseline)[0]


def _doc_questions_vocabulary():
    """The profile's kinds and links as a non-member sees them, or ""."""
    if not GRAPH.enabled:
        return ""
    try:
        prof = orchestrator.for_caller(orchestrator.profile(GRAPH),
                                       ACL.access_for(None, None, None).as_rag())
    except graph.GraphError:
        return ""
    return doc_questions.vocabulary(prof)


def _doc_questions_docs(drive):
    """(documents shown with an excerpt, further names) of the drive: only those
    open to every user of it, newest first."""
    cache = {}
    metas = [m for m in MIRROR.find(drive, "", files_only=True, limit=5000,
                                    visible=lambda p: _open_to_drive(p, cache))
             if not workpack.is_hidden(m.get("path") or "")
             and not source_exclude.is_excluded(m.get("path") or "")
             and not _own_output(m.get("path") or "")]
    metas.sort(key=lambda m: (-(m.get("mtime") or 0), m.get("path") or ""))
    baseline = ACL.access_for(None, None, None)
    corpus_id = corpus.corpus_id_of_path(drive)
    docs = []
    for meta in metas[:doc_questions.MAX_EXCERPTS]:
        path = meta["path"]
        try:
            res = rag_post_json("/rag/document_context", {
                "corpus_id": corpus_id, "tenant_id": TENANT_ID, "source_path": path,
                "max_context_tokens": doc_questions.EXCERPT_TOKENS,
                "access": baseline.as_rag()})
        except (RagError, OSError, ValueError) as e:
            sys.stderr.write("[adapter] doc questions: excerpt failed: %s\n" % e)
            continue
        contexts = [c for c in res.get("contexts") or []
                    if corpus.norm(c.get("source_path") or "") == path]
        text = doc_questions.excerpt(contexts)
        if text:
            docs.append({"path": path, "title": path.rsplit("/", 1)[-1], "excerpt": text})
    shown = {d["path"] for d in docs}
    titles = [m["path"].rsplit("/", 1)[-1] for m in metas if m["path"] not in shown]
    return docs, titles[:doc_questions.MAX_TITLES]


def _doc_questions_model(system, user):
    """The one generation call: JSON, and "background" work on the machine GPU
    gate (P5), which lets chats and tasks go first."""
    if llm.GENERATE == "off" or (llm.GENERATE == "auto" and not llm._ollama_up()):
        raise RuntimeError("model generation is not available")
    num_predict = doc_questions.NUM_PREDICT
    if llm.THINK in ("on", "true", "1"):
        num_predict += office_agent.THINK_NUM_PREDICT
    with gpu_gate.work_class("background"):
        content, _, _ = llm._chat(system, user, timeout=doc_questions.TIMEOUT, stream=False,
                                  num_predict=num_predict,
                                  response_format=doc_questions.SCHEMA)
    return content


# The generation's model (the tests replace it).
DOC_QUESTIONS_MODEL = _doc_questions_model


def _doc_questions_worker(drive, cancel_event=None):
    """One drive's questions, made in the heavy slot. A failure keeps the
    previous questions; no open document leaves none."""
    ran = True
    try:
        if cancel_event is not None and cancel_event.is_set():
            ran = False
            return
        docs, titles = _doc_questions_docs(drive)
        if not docs:
            DOC_QUESTIONS.put(drive, [], "empty")
            return
        system, user = doc_questions.prompt(docs, titles, _doc_questions_vocabulary())
        questions = doc_questions.parse(DOC_QUESTIONS_MODEL(system, user), docs,
                                        spelling.rejected)
        DOC_QUESTIONS.put(drive, questions, "ok" if questions else "empty")
        sys.stderr.write("[adapter] doc questions: %d for a drive from %d documents\n"
                         % (len(questions), len(docs)))
    except Exception as e:  # noqa: BLE001
        DOC_QUESTIONS.fail(drive, e)
        sys.stderr.write("[adapter] doc questions failed: %s\n" % e)
    finally:
        DOC_QUESTIONS_DUE.done(drive, ran)


def _doc_questions_submit(drive):
    try:
        HEAVY_SCHEDULER.submit(uuid.uuid4().hex, DOC_QUESTIONS_USER, drive, (drive,),
                               worker=_doc_questions_worker)
        return True
    except scheduler.QueueFull:
        DOC_QUESTIONS_DUE.done(drive, ran=False)
        DOC_QUESTIONS_DUE.touch(drive)  # the next quiet period tries again
        return False


def _doc_questions_tick():
    for drive in DOC_QUESTIONS_DUE.due():
        _doc_questions_submit(drive)


def _doc_questions_loop():
    while True:
        time.sleep(DOC_QUESTIONS_TICK)
        try:
            _doc_questions_tick()
        except Exception as e:  # noqa: BLE001
            sys.stderr.write("[adapter] doc questions tick failed: %s\n" % e)


def _rebuild_investigation(req_scope, access, start, levels, lang, shared_contact=False):
    """One investigation table run again with this scope and access now, as
    the answer ran it: {run, inv, prof, config}. RagError(status, body) when
    it cannot be: graph down, no investigation in the profile (409), an
    ambiguous start (409), nothing visible (404)."""
    try:
        domain = orchestrator.for_caller(orchestrator.profile(GRAPH), access.as_rag())
    except graph.GraphError as e:
        raise RagError(e.status, e.body)
    cfg = orchestrator.investigate_config(domain, INVESTIGATE_RELATIONS, INVESTIGATE_VIA,
                                          INVESTIGATE_BRANCH, INVESTIGATE_MAX_ROWS,
                                          INVESTIGATE_ANSWER_ROWS, INVESTIGATE_SHARED_CONTACT)
    if cfg is None:
        raise RagError(409, {"ok": False, "error": "the investigation is not available with "
                                                   "the active profile"})
    check = _visible(access)
    run = orchestrator.Run(
        GRAPH, {"corpus_ids": list(req_scope.corpus_ids), "access": access.as_rag()},
        lambda path: req_scope.contains_path(path) and check(path),
        _LANG_NAMES.get(lang, "English"), ORCHESTRATOR_MAX_FACTS, domain,
        name_join=GRAPH_NAME_JOIN, investigate=cfg, doc_refs=DOCUMENT_REFS)
    try:
        inv = investigation_export.investigate(run, start, levels, shared_contact)
    except orchestrator.Clarify as e:
        raise RagError(409, {"ok": False, "error": "ambiguous", "question": e.question})
    except graph.GraphError as e:
        raise RagError(e.status, e.body)
    if inv is None:
        raise RagError(404, {"ok": False, "error": "nothing of this investigation is visible"})
    return {"run": run, "inv": inv, "prof": domain, "config": cfg}


# BV 1.4 / 2.4: what the documents say about each person of an investigation.
PERSON_SUMMARY = person_summary.settings()
_SUMMARY_FOOTER = {"en": "Sources", "hu": "Források", "da": "Kilder", "de": "Quellen"}


def _summary_result(user, drive, request, req_scope, inv, out):
    """The summaries as an answer: markdown with [#n], the cited findings as
    citations, and the investigation, so its export and graph come with it."""
    lang = investigation_export.lang_code(request.get("lang"))
    query = request.get("query") or ""
    _, citations = llm.build_context(out["contexts"])
    aid = confidence.audit_id(user, drive, query, out["text"])
    files = list(dict.fromkeys(c.get("path") for c in citations if c.get("path")))
    display = "%s\n\n---\n**Adatkontroll & Audit Info**\n* %s: %d\n* Audit ID: %s" % (
        out["text"], _SUMMARY_FOOTER.get(lang, "Sources"), len(files), aid)
    result = {"ok": True, "drive": corpus.norm(drive), "user": user,
              "corpus_id": req_scope.corpus_id, "answer": display,
              "backend": "%s (person summaries)" % llm.GEN_MODEL, "action": None,
              "profile": "grounded", "audit_id": aid, "confidence": None,
              "citations": citations, "hits": [],
              "graph": {"calls": [], "investigations": [
                  dict(inv, drives=list(req_scope.drive_roots))]},
              "person_summaries": {"persons": out["persons"], "info": out["info"],
                                   "investigation_audit_id": request.get("audit_id") or None}}
    TRACES.put(aid, {
        "ts": time.time(), "user": user, "drive": corpus.norm(drive),
        "corpus_id": req_scope.corpus_id, "scope": req_scope.as_dict(),
        "action": "person_summaries", "agent": llm.DEFAULT_AGENT, "lang": lang,
        "profile": "grounded", "question": query, "retrieval_query": None,
        "answer": out["text"], "backend": result["backend"], "confidence": None,
        "citations": citations, "hits": []})
    return result


def _summary_worker(job_id, user, drive, cancel_event=None):
    """The person summaries job: the investigation is rebuilt now, with the
    scope and access of the submitting request, inside the heavy slot."""
    if _user_locked(user):
        JOBS.finish(user, drive, job_id, 499, {"ok": False, "error": "user access locked"})
        return
    if JOBS.start(user, drive, job_id) is None:
        return
    request = (JOBS.get(user, drive, job_id) or {}).get("request") or {}
    req_scope = scope.rebuild(drive, request.get("scope_drives"))
    access = acl.Access.from_dict(request.get("access")) or ACL.access_for(user, None, None)
    lang = investigation_export.lang_code(request.get("lang"))
    stage = lambda phase, done, total: JOBS.stage(user, drive, job_id, phase, done, total)
    out, inv = None, None
    try:
        stage("investigate", 0, 0)
        built = _rebuild_investigation(req_scope, access, request.get("start"),
                                       request.get("levels"), lang,
                                       bool(request.get("shared_contact")))
        inv = built["inv"]
        out = person_summary.summarize(
            built["run"], inv, rag_post_json,
            {"corpus_ids": list(req_scope.corpus_ids), "tenant_id": TENANT_ID,
             "access": access.as_rag()},
            lang=_LANG_NAMES.get(lang, "English"), user=user, ids=request.get("ids"),
            config=PERSON_SUMMARY, checkpoints=ANALYSIS_CHECKPOINTS,
            cancel_event=cancel_event, progress=stage)
        code, payload = 200, _summary_result(user, drive, request, req_scope, inv, out)
    except llm.GenerationCancelled as e:
        code, payload = 499, {"ok": False, "error": str(e)}
    except RagError as e:
        code, payload = e.status, e.body
    except Exception as e:  # noqa: BLE001
        code, payload = 500, {"ok": False, "error": str(e)}
    summary = dict(_answer_summary(payload if isinstance(payload, dict) else {}), status=code)
    # Every document read, not only the cited ones: the reading is what is logged.
    summary["sources"] = querylog.sources_of((out or {}).get("sources") or [])
    question = json.dumps({"start": request.get("start"), "levels": request.get("levels"),
                           "audit_id": request.get("audit_id") or None,
                           "ids": len(request.get("ids") or []) or None,
                           "rows": len((inv or {}).get("rows") or []),
                           "people": len((out or {}).get("persons") or [])},
                          ensure_ascii=False, sort_keys=True)
    if not _log_query(user, drive, req_scope, "summary:investigation",
                      request.get("purpose") or {}, question, summary,
                      access=access) and code == 200:
        code, payload = 503, {"ok": False, "error": "query log unavailable"}
    if code == 200:
        sys.stderr.write("[adapter] person summaries (%d people, %d passages) by %s\n" % (
            len(out["persons"]), out["info"]["passages"], user))
    JOBS.finish(user, drive, job_id, code, payload)


# -- the office agent (E30 A8) ----------------------------------------------------
# A task over named folders and files, run as a background job of its own queue
# (one task at a time). Each model call waits for the heavy slot and holds it only
# for that call (office_task.SlotModel). Workspace mode only, off by default.
OFFICE_TASK = office_task.settings()
# AH6 (own_outputs.py): the box's own outputs are never a source. The graph never
# gets one; a standalone box (Matrix) keeps them out of the RAG too and saves each
# user's into a folder only they and the administrators read. A paired box (Office)
# still indexes them: a user may name or select one (R-M8), every other retrieval
# leaves them out (workpack.not_a_source).
OWN_OUTPUT_REASON = "own_output"


def _own_outputs_private():
    return INTEGRATION == integration.MODE_STANDALONE


def _own_outputs_indexed():
    return not _own_outputs_private()


def _own_output(path):
    return own_outputs.is_own_output(path, OFFICE_TASK["result_folder"])


GRAPH_FORWARD.exclude = _own_output
ACL.private_rule = own_outputs.private_rule(OFFICE_TASK["result_folder"],
                                            holds=lambda root: _own_outputs_private(),
                                            assigned=PEOPLE.owner_of_folder)
OWN_OUTPUTS_RETRY = 30.0


def _own_outputs_sweep():
    """AH6, once at start-up: the box's own outputs the index knows are dropped
    from the graph and, where they are not indexed (standalone), from the RAG --
    those an earlier version sent there. Only the index entries go: the files
    stay on the disk, in the listing and in the mirror. The number of paths."""
    paths = sorted({corpus.norm(item.get("path") or "") for item in MIRROR.files()
                    if item.get("path") and _own_output(item["path"])})
    for path in paths:
        try:
            corpus_id = corpus.corpus_id_of_path(path)
        except ValueError:
            continue
        GRAPH_FORWARD.drop_tree(path, corpus_id, False)
        if not _own_outputs_indexed():
            rag_post_json("/index/drop/tree", {"corpus_id": corpus_id, "tenant_id": TENANT_ID,
                                               "path": path, "keep_exact": False})
    return len(paths)


# Files and deletes that were waiting for the graph when the adapter stopped are made
# up for from the box's own files (graph_catchup.py); only an explicit off disables it.
GRAPH_CATCHUP = (os.environ.get("ADAPTER_GRAPH_CATCHUP", "on").strip().lower() != "off")


def _graph_catchup():
    return graph_catchup.CatchUp(
        GRAPH, GRAPH_FORWARD, STORE, MIRROR, _store_holds, corpus.corpus_id_of_path,
        lambda corpus_id, path: corpus.doc_id_of(TENANT_ID, corpus_id, path),
        locked=lambda: STORAGE.is_locked() or _PRESENCE_LOST[0],
        state_path=os.path.join(os.path.dirname(META_PATH), "graph_catchup.json")
        if META_PATH else None)


def _own_outputs_loop(sleep=time.sleep):
    """Retry the sweep until the RAG is reachable."""
    while True:
        if not (STORAGE.is_locked() or _PRESENCE_LOST[0]):
            try:
                count = _own_outputs_sweep()
                if count:
                    sys.stderr.write("[adapter] own outputs: %d kept out of the %s\n" % (
                        count, "graph" if _own_outputs_indexed() else "index and the graph"))
                return count
            except Exception as e:  # noqa: BLE001
                sys.stderr.write("[adapter] own outputs sweep failed: %s\n" % e)
        sleep(OWN_OUTPUTS_RETRY)
# E32: the filling of a task's sample (ADAPTER_TEMPLATE_FILL, ADAPTER_TEMPLATE_MAX_ROWS).
TEMPLATE_FILL = sample_fill.settings()
# The model of the tasks (the tests replace it).
TASK_MODEL = office_agent.LlmModel
# An answer to a task's question and the approval are decided under this lock.
_TASK_LOCK = threading.Lock()


def _office_agent_on():
    return APP_MODE == APP_WORKSPACE and OFFICE_TASK["enabled"]


def _office_own_names():
    """R-K11: the names that make an Office chat question one about the user's own
    company (only to route it to the documents, never shown): the company profile's
    effective name and short name, and ADAPTER_OFFICE_OWN_TERMS."""
    names = office_grounding.own_terms()
    try:
        facts = COMPANY.facts()
    except Exception:  # noqa: BLE001 -- an unreadable profile adds no name
        facts = []
    for fact in facts or ():
        if (fact.get("group"), fact.get("field")) in (("legal", "name"), ("legal", "short_name")) \
                and fact.get("state") == "effective" and str(fact.get("value") or "").strip():
            names.append(str(fact["value"]))
    return names


# The switch at the chat input (R-M3): a chat message never becomes a task by
# itself; in task mode it is proposed as one.
OFFICE_MODE_CHAT, OFFICE_MODE_TASK = "chat", "task"


def _task_source(request, items):
    """The file source of a task: the box's store for its local rooms, the
    ViVeSecBox drives over ws-fs in the name of the caller's ViVeSecBox user
    (none for a standalone box or an unlinked local account)."""
    channel = None
    box_user = request.get("box_user")
    if INTEGRATION != integration.MODE_STANDALONE and box_user:
        channel = workpack.ChannelSource(MIRROR, WSFS, box_user, timeout=GETFILE_TIMEOUT)
    return office_task.source_for(items, workpack.StoreSource(STORE), channel, _store_holds)


def _task_ocr_lookup(req_scope, access):
    """O3: the work pack's `ocr_lookup`: the recognised pages the index holds for
    a scan of the task (/rag/document_ocr), for the same path and version, under
    the request's scope and the caller's ACL; None when it cannot be asked."""
    def lookup(pack_file):
        try:
            corpus_id = req_scope.corpus_id_for_path(pack_file.path)
        except ValueError:
            return None
        try:
            return rag_post_json("/rag/document_ocr", {
                "corpus_id": corpus_id, "tenant_id": TENANT_ID, "source_path": pack_file.path,
                "mtime": pack_file.index_mtime, "size": pack_file.size,
                "access": access.as_rag()})
        except Exception as e:  # noqa: BLE001 -- the scan stays unreadable
            sys.stderr.write("[adapter] task OCR lookup failed: %s\n" % e)
            return None
    return lookup


def _task_lang(request):
    """The engine's language: the request's own when it can be told, else the
    caller's UI language. None leaves it to the engine, as in the harness."""
    if llm.detect_lang(request.get("query") or ""):
        return None
    return _LANG_NAMES.get(str(request.get("lang") or "").strip().lower())


def _task_sample(source, path, req_scope, access):
    """(path, bytes) of a task's sample, checked like the data (scope, ACL,
    hidden files); not read (None) when no filler takes it or filling is off."""
    if not sample_fill.fillable(path, TEMPLATE_FILL):
        return workpack.check_file(source, path, req_scope, _visible(access)), None
    return workpack.fetch_file(source, path, req_scope, _visible(access),
                               max_bytes=sample_fill.MAX_BYTES)


def _task_fill(path, raw, result, store, texts, request, model, library=None, report=None,
               access=None):
    """The fill record of a finished task's sample (sample_fill); `library` the
    meta of a library template (its `path` the extension it is read by); the company
    profile's document fields up to the caller's clearance fill the own party's empty
    fields."""
    if raw is None:
        return sample_fill.skipped(path, TEMPLATE_FILL, library)
    company = company_profile.document_facts(COMPANY.facts(), _clearance_of(access))
    inputs = sample_fill.Inputs(result, store, texts, request.get("query") or "",
                                result.get("lang"), company=company, report=report)
    return sample_fill.prepare(path, raw, inputs, model, TEMPLATE_FILL, library)


# What the task's planner and writer read with the company profile's facts.
_TASK_PROFILE_NOTE = ("(The approved profile of the user's OWN organisation: 'we', 'us' and "
                      "'our company' mean this organisation; take its name, numbers, sites "
                      "and contacts from here. Any other company a document names is another "
                      "party, never the user's own organisation.)")


def _task_profile_texts(request, access, lang):
    """Test 8 (X18): [(title, text)] of the approved company facts up to the caller's
    clearance, a document of a task about the own organisation ("levélvázlat a cégünk
    nevében, aláírás: név, cégjegyzékszám, telephely"): the planner does not ask for them
    and the text's number check finds them. [] for any other task."""
    asked = "\n".join(str(request.get(key) or "") for key in ("query", "root_query"))
    try:
        facts = COMPANY.facts()
    except Exception:  # noqa: BLE001 -- an unreadable profile adds nothing
        return []
    if not facts or not company_profile.asked(asked, _office_own_names()):
        return []
    company = company_profile.profile_context(facts, _clearance_of(access), lang)
    if company is None:
        return []
    title, _, lines = company["text"].partition("\n")
    return [(company["title"], "%s\n%s\n%s" % (title, _TASK_PROFILE_NOTE, lines))]

# What a library template that cannot be used says to the caller (status, error).
_LIBRARY_REFUSALS = {"not_found": (404, "template_not_found"),
                     "not_visible": (403, "template_not_visible"),
                     "library_not_configured": (400, "library_unavailable"),
                     "library_unreadable": (503, "library_unreadable")}


def _library_refusal(error):
    """The WorkPackError of a library template the caller cannot name as a sample;
    None for one that is broken (the task falls back to its own report)."""
    found = _LIBRARY_REFUSALS.get(error.code)
    if found is None:
        return None
    return workpack.WorkPackError(found[1], "the template library: %s" % error.code, [], found[0])


def _task_library(library_id, request):
    """(meta, path, bytes, problem) of a task's library template, with the caller's
    rooms of the request now. WorkPackError for one the caller cannot use (404 not
    found, 403 not visible); a broken one has no bytes and its `problem` code (the
    own report then); bytes are None too when no filler reads its format or filling
    is off. `meta`: id, name and the entry's notices; `path`: "t.<ext>"."""
    rooms = library_rooms(request.get("scope_drives"), request.get("access"))
    try:
        entry = TEMPLATE_LIBRARY.find(library_id, rooms)
    except template_library.LibraryError as e:
        raise _library_refusal(e)
    meta = {"id": entry["id"], "name": entry["name"], "notices": entry.get("notices") or []}
    path = "t.%s" % entry["ext"]
    if not sample_fill.fillable(path, TEMPLATE_FILL):
        return meta, path, None, None
    try:
        raw, _, _ = library_template(library_id, request.get("scope_drives"),
                                     request.get("access"))
    except template_library.LibraryError as e:
        refusal = _library_refusal(e)
        if refusal is not None:
            raise refusal
        return meta, path, None, e.code
    return meta, path, raw, None


def _inventory_task(request):
    """Does a task ask only about its files themselves (R-K3)? Then the listing is the
    result: no file is read, no model asked, no file limit applies. Not with a
    sample: a document to fill needs the engine."""
    return (office_inventory.ask(request.get("query") or "") is not None
            and not office_task.sample_path(request)
            and not office_task.sample_library(request))


def _task_limit(request, entries):
    """(code, body) refusing a selection the task cannot read as asked (R-K3), else
    None. The file types narrow `entries`; over the file limit of one run the
    request must say how it runs: in batches (a count, a total or a list, within
    the batch limit) or only the first files. Never a silent cut: the refusal
    carries the coverage (office_batch.coverage) for the client to offer the
    choice. `request` gets the selection's file count."""
    types = request.get("types") or []
    kept = office_inventory.narrow(entries, types)
    if not kept:
        return 422, {"ok": False, "error": "empty",
                     "message": "the selection holds no file of the types %s"
                                % ", ".join(types)}
    request["selected_files"] = len(kept)
    if _inventory_task(request):
        return None
    conf = OFFICE_TASK
    found = office_batch.coverage(kept, request.get("query") or "", conf["max_files"],
                                  conf["max_batches"], conf["max_bytes"])
    if not found["over"]:
        request.pop("run", None)
        return None
    run = request.get("run")
    if run == office_batch.RUN_FIRST:
        return None
    if run == office_batch.RUN_BATCHES and not found["batchable"]:
        return 409, {"ok": False, "error": "not_batchable", "coverage": found,
                     "message": "the results of this request cannot be combined over "
                                "batches: run it on the first %d files or narrow the "
                                "selection" % found["max_files"]}
    if run == office_batch.RUN_BATCHES and not found["fits"]:
        return 413, {"ok": False, "error": "too_many_batches", "coverage": found,
                     "message": "%d files need %d batches, the limit is %d: narrow the "
                                "selection" % (found["files"], found["batches"],
                                               found["max_batches"])}
    if run == office_batch.RUN_BATCHES:
        return None
    return 413, {"ok": False, "error": "too_many_files", "coverage": found,
                 "message": "%d files, one run reads at most %d: run it in batches, on the "
                            "first files, or narrow the selection"
                            % (found["files"], found["max_files"])}


def _load_merged(store, result):
    """The merged tables of a batched run into a fresh table store, so the deck and
    the sample fill read them as they read a single run's."""
    for table in result.get("tables") or []:
        try:
            entry = store.load(table.get("name") or "batches", list(table.get("keys") or []),
                               [list(row) for row in table.get("rows") or []],
                               source={"file": "batches", "sheet": table.get("name")})
        except Exception as e:  # noqa: BLE001 -- the table stays without a store name
            sys.stderr.write("[adapter] office task: merged table not loaded: %s\n" % e)
            continue
        table["table"] = entry["name"]


def _refined_tables(user, drive, request):
    """R-M9: the result tables of the task a refinement refines (the caller's own job),
    for the engine to see the correction it asks for; None when there is none."""
    parent = request.get("refines")
    job = JOBS.get(user, drive, parent) if parent else None
    tables = (((job or {}).get("result") or {}).get("result") or {}).get("tables")
    return list(tables) if tables else None


def _refined_report(user, drive, request):
    """W5: the report of the task a refinement refines (the caller's own job), or None."""
    parent = request.get("refines")
    job = JOBS.get(user, drive, parent) if parent else None
    report = ((job or {}).get("result") or {}).get("report")
    return report if isinstance(report, dict) else None


def _prose_kind(request, query, sample):
    """R-M16: whether the task is a text written from the documents (prose_task.wants);
    a refinement (W5) also when the request it refines asks for one: "fix the penalty"
    of a contract summary names no document itself."""
    kind = prose_task.wants(query, sample)
    if kind or not request.get("refines"):
        return kind
    return prose_task.wants(request.get("root_query") or "", sample)


def _letter_sender(profile, access):
    """34/3: who signs a template letter: the requester's own profile (name, role) and
    the company profile's name this caller may see; a part not known stays empty."""
    mine = user_profile.clean_or_empty(profile)
    try:
        company = company_profile.document_facts(COMPANY.facts(), _clearance_of(access))
    except Exception:  # noqa: BLE001 -- an unreadable profile leaves the placeholder
        company = {}
    return {"name": mine.get("name") or "", "role": mine.get("role") or "",
            "company": company.get(("legal", "name")) or ""}


def _task_worker(job_id, user, drive, cancel_event=None):
    """One office agent task (_task_job), its model calls traced (36/1: run_trace)."""
    with llm.traced_calls():
        return _task_job(job_id, user, drive, cancel_event)


def _run_trace(pack, result):
    """36/1 (Z1): where two runs of the same task part: the hash of the work pack (and
    of each file), and of each model call's input and output, in order, with the role
    and step of the engine's calls (the report's, the deck's and the sample's have
    none). Hashes and names only, never a text or a figure."""
    named = {}
    for call in (result or {}).get("model_calls") or []:
        if call.get("input_sha"):
            named.setdefault(call["input_sha"], (call.get("role"), call.get("step")))
    calls = []
    for call in llm.traced() or []:
        role, step = named.get(call.get("in"), (None, None))
        calls.append({"role": role, "step": step, "in": call.get("in"), "out": call.get("out"),
                      "tokens": call.get("tokens"), "done": call.get("done")})
    out = {"run": llm.run_digest(calls), "calls": calls}
    if pack is not None:
        out.update(pack.fingerprint())
    return out


def _log_run_trace(job_id, trace):
    for number, call in enumerate(trace["calls"], 1):
        sys.stderr.write("[adapter] task %s call %d %s/%s in=%s out=%s tokens=%s done=%s\n" % (
            job_id, number, call["role"] or "-", call["step"] or "-", call["in"],
            call["out"] or "-", call["tokens"], call["done"] or "-"))
    # the files by their place in the pack (sorted by path), not by name
    sys.stderr.write("[adapter] task %s trace run=%s pack=%s files=%s\n" % (
        job_id, trace["run"], trace.get("pack") or "-",
        ",".join(sha for _path, sha in trace.get("files") or []) or "-"))


def _task_job(job_id, user, drive, cancel_event=None):
    """One office agent task: the work pack is built again, inside the scope of
    the request, the engine runs on it and a finished task gets its report
    description (the draft). Nothing is saved here (see /ui/task/save), except
    the complete result of a scheduled run (F2, _schedule_finished)."""
    if _user_locked(user):
        JOBS.finish(user, drive, job_id, 499, {"ok": False, "error": "user access locked"})
        return
    if JOBS.start(user, drive, job_id) is None:
        return
    cancel_event = cancel_event or threading.Event()
    request = (JOBS.get(user, drive, job_id) or {}).get("request") or {}
    req_scope = scope.rebuild(drive, request.get("scope_drives"))
    access = acl.Access.from_dict(request.get("access")) or ACL.access_for(user, None, None)
    conf = OFFICE_TASK
    items = list(request.get("items") or [])
    sample = office_task.sample_path(request)
    library_id = office_task.sample_library(request)
    named = items + ([sample] if sample else [])
    running = []

    def on_call():
        if running:
            phase, done, total, steps = office_task.progress(running[0])
            JOBS.update(user, drive, job_id, progress_phase=phase, progress_done=done,
                        progress_total=total, task_steps=steps)

    def slot():
        return HEAVY_SCHEDULER.slot(job_id, user, drive)

    inner = TASK_MODEL()
    # F1: the user's own profile is the planner's and the editor's background;
    # its base language is the task's only when the user asked for that.
    mine = USER_PROFILES.profile(user)
    background = user_profile.prompt_block(mine)
    task_lang = user_profile.answer_language(mine) or _task_lang(request)
    profile_texts = _task_profile_texts(
        request, access, task_lang or llm.detect_lang(request.get("query") or "")
        or request.get("lang"))
    pack, store, result, fill, sample_raw = None, None, None, None, None
    library, problem = None, None
    query = request.get("query") or ""
    run = request.get("run")
    types = list(request.get("types") or [])
    stores = []
    try:
        JOBS.stage(user, drive, job_id, "pack", 0, len(items))
        office_task.check_scope(named, req_scope)
        source = _task_source(request, named)
        groups, mode, selected, listed = None, None, None, None
        if run or types or _inventory_task(request):
            # R-K3: the selection is listed first (metadata only); the runs read
            # explicit files of it.
            if not source.available():
                raise workpack.WorkPackError("source_unavailable",
                                             "the file source (%s) is not available"
                                             % source.name, status=503)
            try:
                requested, entries, skipped = workpack.inventory(
                    source, items, req_scope, visible=_visible(access),
                    result_folder=conf["result_folder"], exclude=[sample] if sample else ())
            except workpack.SourceUnavailable as e:
                raise workpack.WorkPackError("source_unavailable", str(e), status=503)
            entries = office_inventory.narrow(entries, types)
            selected = len(entries)
            listed = (requested, skipped)
            if not entries:
                raise workpack.WorkPackError("empty", "the selection holds no file of the "
                                             "types asked", skipped, 422)
            if _inventory_task(request):
                groups, mode = [], "inventory"
            elif selected > conf["max_files"] and run == office_batch.RUN_BATCHES:
                groups, mode = office_batch.split(entries, conf["max_files"],
                                                  conf["max_bytes"]), office_batch.RUN_BATCHES
            elif selected > conf["max_files"] and run == office_batch.RUN_FIRST:
                groups, mode = [entries[:conf["max_files"]]], office_batch.RUN_FIRST
            else:
                groups = [entries]
        # R-M13: past the answered rounds allowed, the task computes with the
        # assumed answers instead of asking once more.
        capped = int(request.get("question_round") or 0) >= conf["question_rounds"]

        def run_pack(pack_items, note=None, ask=None):
            """Build one work pack, load it and run the engine on it: (pack, store,
            result, texts); the store stays open for the report."""
            nonlocal sample, sample_raw, library, problem
            built = workpack.build(source, pack_items, req_scope,
                                   workpack.rag_extractor(rag_post_json),
                                   visible=_visible(access),
                                   result_folder=conf["result_folder"],
                                   limits=office_task.pack_limits(conf),
                                   exclude=[sample] if sample else (),
                                   ocr_lookup=_task_ocr_lookup(req_scope, access))
            if sample and sample_raw is None and not library:
                sample, sample_raw = _task_sample(source, sample, req_scope, access)
            elif library_id and library is None and problem is None:
                library, sample, sample_raw, problem = _task_library(library_id, request)
            opened = office_task.table_store(conf)
            stores.append(opened)
            built.load(opened)
            description, found = office_agent.pack_inputs(built, opened)
            # Test 8 (X18): first, so no text budget cuts it.
            found = profile_texts + found
            if sample:
                description = office_agent.with_sample(
                    description, library["name"] if library else sample,
                    sample_fill.asks(sample, sample_raw, TEMPLATE_FILL))
            if cancel_event.is_set():
                raise office_agent.AgentError("cancelled", "the task was cancelled")
            context = request.get("context")
            if note:
                context = "%s\n\n%s" % (context, note) if context else note
            if request.get("schedule_note"):
                # F2: the run's date, for the request's relative periods
                context = "%s\n\n%s" % (context, request["schedule_note"]) if context \
                    else request["schedule_note"]
            stop = office_agent.ASK_UNATTENDED if request.get("schedule_id") \
                else office_agent.ASK_STOP
            task = office_agent.Task(
                query, opened, description, found,
                model=office_task.SlotModel(slot, cancel_event, inner, on_call),
                limits=office_task.agent_limits(conf), lang=task_lang,
                params=request.get("params") or {}, cancel=cancel_event,
                context=context, origin=request.get("root_query"),
                answered=request.get("answered"), sample=bool(sample),
                ask=ask or (office_agent.ASK_ASSUME if capped else stop),
                background=background, prose=bool(_prose_kind(request, query, sample)),
                before=_refined_tables(user, drive, request) if groups is None else None,
                figures=_task_figures(query, built, req_scope, access), today=_case_day())
            running[:] = [task]
            return built, opened, task.run(), found

        if mode == "inventory":
            # A question about the files themselves: the listing answers it, no
            # file is read and no model is asked.
            entries = office_inventory.narrow(entries, office_inventory.ask(query)["types"])
            result = office_inventory.result(
                query, entries, listed[1], req_scope.drive_roots,
                request.get("lang") or llm.detect_lang(query))
            pack = workpack.WorkPack(source.name, listed[0],
                                     [workpack.PackFile(e["path"], e.get("size"), e.get("mtime"))
                                      for e in entries], listed[1])
            texts = []
        elif groups is None:
            pack, store, result, texts = run_pack(items)
        else:
            runs, packs, texts, shape = [], [], [], None
            # AE9: the amounts the documents write, read by the code batch after batch
            amounts = None
            count_asked = mode == office_batch.RUN_BATCHES and aggregate.asks_for_count(query)
            # the administrator's VAT rates (vat.py), one reading for the whole task
            rates = _vat_table() if count_asked else None
            total = len(groups)
            done = 0
            for index, group in enumerate(groups, 1):
                if cancel_event.is_set():
                    raise office_agent.AgentError("cancelled", "the task was cancelled")
                paths = [entry["path"] for entry in group]
                note = None
                if mode == office_batch.RUN_BATCHES:
                    JOBS.update(user, drive, job_id, batch_index=index, batch_total=total)
                    note = office_batch.context_note(index, total, selected, done + 1,
                                                     done + len(paths), shape)
                elif mode == office_batch.RUN_FIRST:
                    note = office_batch.first_note(selected, len(paths))
                # Later batches compute with the first one's answers assumed: one
                # question round for the whole selection.
                built, opened, found, read = run_pack(
                    paths, note, office_agent.ASK_ASSUME if index > 1 else None)
                done += len(paths)
                if index == 1 and found["status"] == office_agent.QUESTION:
                    pack, store, result, texts = built, opened, found, read
                    runs = None
                    break
                runs.append({"result": found, "files": paths})
                packs.append(built)
                texts += read
                if count_asked:
                    amounts = doc_amounts.add(amounts, doc_amounts.collect(
                        doc_amounts.of_pack(built), rates=rates))
                if mode == office_batch.RUN_BATCHES:
                    # Only the batch's result tables are kept (unified memory).
                    opened.close()
                    stores.remove(opened)
                if index == 1:
                    shape = [(table.get("name"), table.get("keys") or table.get("columns") or [])
                             for table in found.get("tables") or []]
            if runs is not None:
                pack = workpack.WorkPack(
                    source.name, listed[0], [f for built in packs for f in built.files],
                    list(listed[1]) + [item for built in packs for item in built.skipped])
                pack.seconds = sum(built.seconds for built in packs)
                if mode == office_batch.RUN_BATCHES:
                    result = office_batch.merge(runs, selected, conf["max_files"], amounts)
                    for opened in stores:
                        opened.close()
                    stores.clear()
                    store = office_task.table_store(conf)
                    stores.append(store)
                    _load_merged(store, result)
                else:
                    result = runs[0]["result"]
                    store = stores[-1]
                    if mode == office_batch.RUN_FIRST:
                        result["batching"] = {"mode": office_batch.RUN_FIRST, "files": selected,
                                              "read": len(runs[0]["files"]),
                                              "max_files": conf["max_files"]}
        if types and result is not None and result.get("status") != office_agent.QUESTION:
            result.setdefault("batching", {})["types"] = types
        if mode != "inventory" and result is not None:
            # AG1: a net or gross amount the request names is in the result, else not done
            asked_amounts.settle(result)
        if capped and any(question.get("status") in ("open", "assumed")
                          for question in result.get("questions") or []):
            result["question_limit"] = int(request.get("question_round") or 0)
        on_call()
        report = None

        def run_phase(seconds, work):
            """AK16 follow-up: `work(phase)` within its own time (the report, the deck and
            the template fill each get one): (its value, whether the time ran out). A
            model call or wait cut by the time comes up as a cancel of the task's model
            and is told from a real cancel here: the value is then None."""
            with office_task.Phase(cancel_event, seconds) as phase:
                try:
                    return work(phase), phase.expired
                except Exception as e:  # noqa: BLE001 -- a stop the time caused
                    if cancel_event.is_set() or not phase.timed_out():
                        raise
                    if not isinstance(e, (office_agent.AgentError, gpu_gate.OutOfTime,
                                          gpu_gate.Aborted, llm.GenerationCancelled)) and \
                            getattr(e, "code", None) != "cancelled":
                        sys.stderr.write("[adapter] task %s: a phase out of time stopped on "
                                         "%s: %s\n" % (job_id, type(e).__name__, e))
                    return None, True

        def written_report(work):
            """The report of `work(phase)`; past the report phase's time the editor's text is
            left out (the code words the report) and the result is partial."""
            found, expired = run_phase(conf["report_seconds"], work)
            if found is None:
                found = task_report.describe(result, None, store=store, texts=texts)
            if expired:
                task_report.phase_limited(found, result, "report")
            return found

        def plan_deck(report):
            # B3: a deck follows the slides the request or an outline file lists.
            def work(phase):
                model = office_task.SlotModel(slot, phase.stop, inner)
                deck = deck_outline.plan(
                    report, result, query, texts, model,
                    company=company_profile.document_facts(COMPANY.facts(),
                                                           _clearance_of(access)),
                    store=store, sample=sample)
                if phase.expired:
                    # a deck the time cut short is left out, not half made
                    return
                if deck:
                    report["deck"] = deck
                if deck and DECK_RENDER.enabled and deck_vision.applies(report) and \
                        not cancel_event.is_set():
                    # item 7: the model looks at the drawn slides; the code fixes what it names
                    JOBS.stage(user, drive, job_id, "deck_check", 0, 0)
                    deck_vision.check(
                        report,
                        lambda checked: office_task.render(
                            checked, "pptx", master=_schedule_master(req_scope, access),
                            logo=_company_logo()),
                        lambda data, width=None: DECK_RENDER.render(
                            data, width, abort=phase.stop, seconds=phase.left()),
                        model)

            _, expired = run_phase(conf["deck_seconds"], work)
            if expired and not cancel_event.is_set():
                task_report.phase_limited(report, result,
                                          "deck_check" if report.get("deck") else "deck")

        if mode == "inventory" and not cancel_event.is_set():
            # The inventory's tables and texts are worded by the code: no editor call.
            report = task_report.describe(result, None, store=None, texts=())
        elif not cancel_event.is_set() and (_prose_kind(request, query, sample) or
                                            result.get("text_only")) and \
                prose_task.applies(result):
            # R-M16: a presentation or a document with nothing to calculate is written
            # from the documents' text; never "done" without it. A refinement's (W5) is
            # written from the result it refines and keeps its unnamed parts. X20: so is
            # a task over documents only whose planner found nothing to compute.
            JOBS.stage(user, drive, job_id, "report", 0, 0)
            report = written_report(lambda phase: prose_task.finish(
                result, office_task.SlotModel(slot, phase.stop, inner),
                texts, store=store, background=background,
                context=request.get("context"),
                previous=_refined_report(user, drive, request),
                sender=_letter_sender(mine, access)))
            if result["status"] == office_agent.DONE:
                plan_deck(report)
        elif not cancel_event.is_set() and result["status"] in (office_agent.DONE,
                                                                office_agent.PARTIAL):
            JOBS.stage(user, drive, job_id, "report", 0, 0)
            report = written_report(lambda phase: task_report.describe(
                result, office_task.SlotModel(slot, phase.stop, inner),
                store=store, texts=texts, background=background))
            plan_deck(report)
        elif not cancel_event.is_set() and result["status"] == office_agent.FAILED:
            # K1: nothing was computed: the panel still says why and what is missing,
            # worded by the code (no editor call); there is nothing to approve or save.
            # The documents' text only gives the labels their accents (no model call).
            report = task_report.describe(result, None, store=store, texts=texts)
        if report is not None and request.get("schedule_id"):
            _schedule_notes(report, request)
        if sample and report is not None and not cancel_event.is_set() and \
                result["status"] in (office_agent.DONE, office_agent.PARTIAL):
            JOBS.stage(user, drive, job_id, "template", 0, 0)
            if problem:
                fill = sample_fill.broken(library, sample_fill.format_of(sample), problem)
            else:
                fill, expired = run_phase(conf["template_seconds"], lambda phase: _task_fill(
                    sample, sample_raw, result, store, texts, request,
                    office_task.SlotModel(slot, phase.stop, inner),
                    library, report, access))
                if expired and not cancel_event.is_set() and (
                        fill is None or fill.get("status") != sample_fill.FILLED):
                    fill = sample_fill.timed_out(sample, sample_raw, library)
                    task_report.phase_limited(report, result, "template")
        if cancel_event.is_set():
            code, payload = 499, {"ok": False, "kind": office_task.KIND, "error": "cancelled"}
        else:
            code, payload = 200, office_task.job_result(result, report, pack, fill)
    except office_agent.AgentError as e:
        if e.code == "cancelled" or cancel_event.is_set():
            code, payload = 499, {"ok": False, "kind": office_task.KIND, "error": "cancelled"}
        else:
            code = 503 if e.code == "model_off" else 422
            payload = {"ok": False, "kind": office_task.KIND, "error": e.code,
                       "message": str(e)}
    except workpack.WorkPackError as e:
        code, payload = e.status, dict(e.as_dict(), ok=False, kind=office_task.KIND)
    except Exception as e:  # noqa: BLE001
        # Q6: the details go to the log, never to the user (no raw SQLite text)
        sys.stderr.write("[adapter] task %s failed: %s: %s\n" % (job_id, type(e).__name__, e))
        code, payload = 500, {"ok": False, "kind": office_task.KIND, "error": "internal_error",
                              "message": "the task stopped on an internal error"}
    finally:
        for opened in stores:
            opened.close()
        if store is not None and store not in stores:
            store.close()
    summary = office_task.log_summary(payload, code, pack, office_task.sample_label(request))
    trace = _run_trace(pack, result)
    if code == 200:
        payload["run_trace"] = trace
    summary["run"] = trace["run"]
    # Whether the task read the conversation, never what it read; the files of
    # the results it followed count among its sources.
    summary.update(follow_up=bool(request.get("context")), refines=request.get("refines"))
    summary["sources"] = list(dict.fromkeys(list(summary.get("sources") or [])
                                            + list(request.get("context_files") or [])))
    if not _log_query(user, drive, req_scope, "task", request.get("purpose") or {},
                      request.get("query") or "", summary,
                      access=access) and code == 200:
        code, payload = 503, {"ok": False, "kind": office_task.KIND,
                              "error": "query log unavailable"}
    sys.stderr.write("[adapter] office task %s by %s: %s %s (%d file(s), %d model call(s))\n" % (
        job_id, user, code, payload.get("task_status") or payload.get("error"),
        len(pack.files) if pack is not None else 0,
        len((result or {}).get("model_calls") or [])))
    _log_run_trace(job_id, trace)
    extra = {}
    if request.get("schedule_id"):
        extra = _schedule_finished(user, drive, job_id, request, code, payload, req_scope,
                                   access)
    JOBS.finish(user, drive, job_id, code, payload, **extra)


TASKS = scheduler.HeavyScheduler(_task_worker, max_queued_per_user=OFFICE_TASK["queue_max"],
                                 workers=HEAVY_WORKERS)


# -- shutting the box down (E70, box_power.py) ------------------------------------------
# While the host shuts the machine down after the jobs, both heavy queues refuse new
# jobs, and the adapter tells the host how many of its own still run or wait.
POWER_TICK = 2
# A new job is refused with 409 (like the power endpoints), before any job exists.
_DRAINING_REFUSAL = (409, {"ok": False, "error": "box_shutting_down",
                           "message": "the box is shutting down and takes no new job"})


def _drop_refused(user, drive, job_id):
    """A job created a moment before its queue refused it never reaches the list."""
    JOBS.cancel_queued(user, drive, job_id)
    JOBS.delete(user, drive, job_id)


def _power_job_counts():
    """(running, queued) jobs, each counted once: a running task also holds a heavy
    slot for its model calls, which is the same job, not a second one."""
    running, queued = set(), set()
    for queue in (HEAVY_SCHEDULER, TASKS):
        r, q = queue.job_ids()
        running.update(r)
        queued.update(q)
    return len(running), len(queued - running)


def _power_tick():
    draining = POWER.draining()
    for queue in (HEAVY_SCHEDULER, TASKS):
        queue.set_draining(draining)
    if draining:
        POWER.report_jobs(*_power_job_counts())
        code = POWER.stopping_code()
        if code:
            JOBS.interrupt_active(code)
    return draining


def _power_loop():
    was = False
    while True:
        try:
            draining = _power_tick()
            if draining != was:
                sys.stderr.write("[adapter] power: %s\n" % (
                    "the box shuts down, new jobs are refused" if draining else "jobs accepted again"))
                was = draining
        except Exception as e:  # noqa: BLE001
            sys.stderr.write("[adapter] power tick failed: %s\n" % e)
        time.sleep(POWER_TICK)


# -- scheduled tasks (F2, R-M12) ------------------------------------------------------
# A finished and approved task runs again by a rule (task_schedule.py), in the name
# of its user, as an ordinary task of the queue above (one at a time, the GPU gate's
# "task" class). Its scope and ACL are computed again at every run and only narrow
# the stored ones; a complete ("done") result is saved without a person's approval,
# a partial one waits for it, a question or a failure only shows in the list.
SCHEDULE = task_schedule.settings()
SCHEDULES = schedstore.ScheduleStore.from_env()
# The Hungarian calendar of working days the rules' `holiday` handling uses: the
# kit's data plus the administrator's file (workcalendar.py).
WORK_CALENDAR = workcalendar.AdminStore.from_env()
workcalendar.reload(WORK_CALENDAR)
BOX_TZ, BOX_TZ_NAME = recurrence.box_zone()
# The machine's zone set from the administration page (AI26 box_timezone.py): the host acts.
BOX_TIMEZONE = box_timezone.ZoneChannel.from_env(BOX_TZ_NAME)
_ADDED_INSTRUCTIONS = {"Hungarian": "Kiegészítő utasítások:", "Danish": "Yderligere instruktioner:",
                       "German": "Zusätzliche Anweisungen:"}
# What a scheduled run takes over from the approved task's request: never the
# conversation it was asked in (a run reads fresh data, not an earlier result).
_SCHEDULE_KEEP = ("kind", "items", "params", "lang", "purpose", "run", "types", "sample",
                  "with_report", "answered", "box_user", "scope_drives", "added_items")


def _office_schedule_on():
    return _office_agent_on() and SCHEDULE["enabled"] and SCHEDULES.enabled() and \
        JOBS.enabled()


def _matrix_schedule_on():
    """The Matrix's schedules (standalone mode without the office agent): a finished
    background task of the task list runs again (the Matrix schedules section below)."""
    return INTEGRATION == integration.MODE_STANDALONE and not _office_agent_on() and \
        SCHEDULE["enabled"] and SCHEDULES.enabled() and JOBS.enabled()


def _schedule_on():
    return _office_schedule_on() or _matrix_schedule_on()


def _matrix_caller_ok(caller):
    """Who may schedule in the Matrix: a signed-in user, when the box can ask the
    auth service for the account's state and rooms at every run (/auth/link/principal
    with the principal key); without it no run could be checked, so none is made."""
    return caller is not None and bool(caller.user) and LINK.enabled


def _schedule_caller_ok(caller):
    """Who may schedule: a ViVeSecBox user (the tile), whose drives the box can
    confirm without a live request, and on a paired box a web (local) account, whose
    state, roles and rooms the auth service answers without a session
    (/auth/link/principal, the link key). Standalone mode has no such call."""
    if caller is None or not caller.user:
        return False
    if caller.local:
        return TWO_CHANNEL and LINK.enabled
    return INTEGRATION != integration.MODE_STANDALONE


def _schedule_is_local(record):
    """Whether a schedule belongs to a web (local) account: its user is in the local
    namespace, which a ViVeSecBox user can never name (_authenticate)."""
    return str(record.get("user") or "").casefold().startswith(identity.LOCAL_USER_PREFIX)


def _schedule_principal(record):
    """The web account of a local schedule as the auth service knows it now
    (authlink.AuthLink.principal); authlink.LinkError when it cannot answer."""
    if not (TWO_CHANNEL and LINK.enabled):
        raise authlink.LinkError(503, "link_unavailable")
    return LINK.principal(str(record["user"])[len(identity.LOCAL_USER_PREFIX):])


def _schedule_query(user, drive, job):
    """The request a schedule runs: a refinement's (R-M9) is the original request with
    the refining messages under "Additional instructions:", in their order."""
    chain, seen = [], set()
    current = job
    while current is not None and current.get("job_id") not in seen:
        seen.add(current.get("job_id"))
        request = current.get("request") or {}
        chain.insert(0, str(request.get("query") or "").strip())
        parent = request.get("refines")
        current = JOBS.get(user, drive, parent) if parent else None
    request = job.get("request") or {}
    if len(chain) == 1 and request.get("root_query") and request.get("refines"):
        chain.insert(0, str(request["root_query"]).strip())
    chain = [text for text in chain if text]
    if len(chain) <= 1:
        return chain[0] if chain else ""
    label = _ADDED_INSTRUCTIONS.get(str(request.get("lang") or ""), "Additional instructions:")
    return "%s\n\n%s\n%s" % (chain[0], label, "\n".join("- %s" % text for text in chain[1:]))


def _schedule_target(record):
    """Where a schedule saves: its target, or the drive of its task."""
    return corpus.norm(record.get("target") or record.get("drive") or "")


def _schedule_roots(record, target=True):
    """The drives a run needs: its folders' and files', its sample's, its target
    (`target=False`: only the drives it reads)."""
    request = record.get("request") or {}
    if _is_matrix_schedule(record):
        roots = [corpus.norm(root) for root in request.get("scope_drives") or []]
        if target:
            roots.append(_schedule_target(record))
        return [root for root in dict.fromkeys(roots) if root]
    paths = list(request.get("items") or []) + [office_task.sample_path(request) or ""]
    roots = [corpus.drive_root_of_path(corpus.norm(path)) for path in paths if path]
    if target:
        roots.append(_schedule_target(record))
    return [root for root in dict.fromkeys(roots) if root]


def _schedule_granted(record, principal=None):
    """The drives the schedule's user is granted now, without a request: the
    entitlements file, the box's fresh answer (drive_probe, never cached; asked only
    for drives the file does not grant) and the local rooms of the linked account.
    A web account's (`principal`, _schedule_principal): what its web channel would
    give it now (_web_drives) -- its rooms and its linked ViVeSecBox user's
    entitled drives, never the box probe, which its requests do not get either.
    drive_probe.ChannelDown when the box cannot be asked."""
    if _schedule_is_local(record):
        if not principal or principal.get("state") != "active":
            return set()
        return set(_web_drives(_schedule_caller(record, principal)))
    request = record.get("request") or {}
    box_user = request.get("box_user") or record.get("user")
    needed = [corpus.norm(root) for root in request.get("scope_drives") or []]
    needed = list(dict.fromkeys(needed + [_schedule_target(record)]))
    granted = set()
    if ENTITLEMENTS is not None:
        for raw in ENTITLEMENTS.drives_for(box_user):
            root = corpus.norm(str(raw or ""))
            try:
                corpus.corpus_id_of_drive(root)
            except ValueError:
                continue
            if not corpus.is_local(root):
                granted.add(root)
    if SCOPE_ALL_DRIVES:
        granted.update(root for root in _known_drive_roots() if not corpus.is_local(root))
    shared = [root for root in needed if not corpus.is_local(root)]
    if any(root not in granted for root in shared) and SCOPE_BOX_PROBE and \
            integration.vivesecbox_surfaces(INTEGRATION):
        granted.update(DRIVE_PROBE.drives_for(box_user, fresh=True, strict=True))
    if any(corpus.is_local(root) for root in needed) and TWO_CHANNEL and LINK.enabled:
        account = LINK.account(box_user, False)
        if account.get("username"):
            granted.update(root for root in (corpus.norm(raw) for raw in
                                             account.get("drives") or ())
                           if corpus.is_local(root))
    return granted


def _schedule_caller(record, principal=None):
    """Whom a run acts as. A web account's identity is built from `principal` (its
    state now, _schedule_principal): its roles, groups, rooms and linked ViVeSecBox
    user, as its next token would carry them; without one it has no rights."""
    request = record.get("request") or {}
    if _schedule_is_local(record):
        account = principal if (principal or {}).get("state") == "active" else {}
        rooms = tuple(raw for raw in account.get("drives") or ()
                      if corpus.is_local(corpus.norm(str(raw or ""))))
        return identity.Identity(record["user"], identity.SOURCE_TOKEN,
                                 groups=account.get("groups"), roles=account.get("roles"),
                                 drives=rooms, vvs_user=account.get("vvs_user"), local=True)
    return identity.Identity(request.get("box_user") or record.get("user"),
                             identity.SOURCE_HEADER, upn=record.get("upn"))


def _schedule_shift(record, due):
    """The run's request: its periods moved to the run's day (D4), in the request,
    the answers and the parameters. (query, answered, params, shifts)."""
    request = record.get("request") or {}
    created = recurrence.local_date(record.get("template_created") or record["created"], BOX_TZ)
    run = recurrence.local_date(due, BOX_TZ)
    query, shifts = task_checks.shift_periods(request.get("query") or "", created, run)
    answered = []
    for item in request.get("answered") or []:
        moved, more = task_checks.shift_periods(str(item.get("answer") or ""), created, run)
        answered.append(dict(item, answer=moved))
        shifts += more
    params = {}
    for name, value in (request.get("params") or {}).items():
        moved, more = task_checks.shift_periods(str(value), created, run) \
            if isinstance(value, str) else (value, [])
        params[name] = moved
        shifts += more
    return query, answered, params, list(dict.fromkeys(tuple(pair) for pair in shifts))


def _schedule_note(due):
    day = datetime.datetime.fromtimestamp(due, BOX_TZ)
    return ("Scheduled run: nobody reviews it before it is saved. The run date is %s (%s), "
            "in the box's time zone (%s). Read every relative period of the request (last "
            "week, yesterday, this month) from this date."
            % (day.strftime("%Y-%m-%d"), day.strftime("%A"), BOX_TZ_NAME))


def _schedule_launch(record, due, catchup, manual=False):
    """Queue one run of a schedule: (task_schedule.LAUNCHED, job_id), or why not.
    `manual`: "Run now", `due` is now (the periods move to today)."""
    user, drive, sid = record["user"], record["drive"], record["schedule_id"]
    template = record.get("request") or {}
    principal = None
    if _schedule_is_local(record):
        try:
            principal = _schedule_principal(record)
        except authlink.LinkError:
            return task_schedule.RETRY, "lifecycle_unavailable"
        if principal.get("state") != "active":
            sys.stderr.write("[adapter] schedule %s of %s: the account is %s -> paused\n"
                             % (sid, user, principal.get("state")))
            return task_schedule.PAUSE, task_schedule.USER_LOCKED
    caller = _schedule_caller(record, principal)
    state = _user_locked(user, *caller.keys())
    if state == "unavailable":
        return task_schedule.RETRY, "lifecycle_unavailable"
    if state:
        return task_schedule.PAUSE, task_schedule.USER_LOCKED
    try:
        granted = _schedule_granted(record, principal)
    except drive_probe.ChannelDown:
        return task_schedule.RETRY, task_schedule.SOURCE_UNAVAILABLE
    kept = [root for root in template.get("scope_drives") or [] if corpus.norm(root) in granted]
    target = _schedule_target(record)
    if not kept or target not in granted or any(
            root not in [corpus.norm(k) for k in kept]
            for root in _schedule_roots(record, target=False)):
        sys.stderr.write("[adapter] schedule %s of %s: a drive is no longer granted -> paused\n"
                         % (sid, user))
        return task_schedule.PAUSE, task_schedule.OUT_OF_SCOPE
    query, answered, params, shifts = _schedule_shift(record, due)
    request = {key: template[key] for key in _SCHEDULE_KEEP if key in template}
    request.update(query=query, answered=answered, params=params, scope_drives=kept,
                   access=_access_of(caller).to_dict(), origin="background", continues=None,
                   task_title=record.get("title"), schedule_id=sid, schedule_due=due,
                   schedule_catchup=bool(catchup), schedule_shift=[list(p) for p in shifts],
                   schedule_note=_schedule_note(due), schedule_target=target,
                   schedule_manual=bool(manual))
    if principal is not None:
        # the ViVeSecBox user the account is linked to now, not when it was scheduled
        request["box_user"] = caller.vvs_user
    named = list(request.get("items") or []) + ([office_task.sample_path(request)]
                                                if office_task.sample_path(request) else [])
    if not _task_source(request, named).available():
        return task_schedule.RETRY, task_schedule.SOURCE_UNAVAILABLE
    if TASKS.draining():
        return task_schedule.RETRY, task_schedule.SHUTTING_DOWN
    # after the drain check: a "new" case run issues its number here
    refused = _schedule_case_purpose(record, request)
    if refused is not None:
        return refused
    job_id = uuid.uuid4().hex
    JOBS.create(job_id, user, drive, request)
    try:
        TASKS.submit(job_id, user, drive, (job_id, user, drive))
    except scheduler.QueueFull as e:
        _drop_refused(user, drive, job_id)
        return task_schedule.RETRY, (task_schedule.SHUTTING_DOWN
                                     if isinstance(e, scheduler.Draining)
                                     else task_schedule.QUEUE_FULL)
    sys.stderr.write("[adapter] schedule %s of %s: run %s queued (due %s%s)\n" % (
        sid, user, job_id, recurrence.local_text(due, BOX_TZ), ", catch-up" if catchup else ""))
    return task_schedule.LAUNCHED, job_id


def _schedule_skipped(record, due, reason, count=1):
    """A run that did not happen, as a failed task of the list (its "new" mark tells)."""
    user, drive, sid = record["user"], record["drive"], record["schedule_id"]
    template = record.get("request") or {}
    job_id = uuid.uuid4().hex
    info = {"schedule_id": sid, "due": due, "outcome": "skipped", "reason": reason,
            "count": int(count or 1)}
    if _is_matrix_schedule(record):
        # a Matrix task of the list, not an office task (its panel opens the result)
        JOBS.create(job_id, user, drive, {
            "origin": "background", "query": template.get("query") or "",
            "action": template.get("action"), "task_title": record.get("title"),
            "scope_drives": list(template.get("scope_drives") or []), "schedule_id": sid,
            "schedule_due": due, "purpose": template.get("purpose") or {}})
        kind = None
    else:
        JOBS.create(job_id, user, drive, {
            "kind": office_task.KIND, "origin": "background",
            "query": template.get("query") or "",
            "task_title": record.get("title"), "items": list(template.get("items") or []),
            "scope_drives": list(template.get("scope_drives") or []), "schedule_id": sid,
            "schedule_due": due})
        kind = office_task.KIND
    JOBS.finish(user, drive, job_id, 409, {"ok": False, "kind": kind,
                                           "error": "schedule_skipped", "reason": reason,
                                           "count": info["count"], "due": due},
                schedule_run=info, **_schedule_notice(record, "skipped"))
    sys.stderr.write("[adapter] schedule %s of %s: %d run(s) skipped: %s\n"
                     % (sid, user, info["count"], reason))


class _ScheduleHooks:
    """The box's side of the runner (task_schedule.Runner)."""

    @staticmethod
    def job_status(record):
        job_id = (record.get("pending") or {}).get("job_id")
        try:
            job = JOBS.get(record["user"], record["drive"], job_id) if job_id else None
        except ValueError:
            job = None
        return job.get("status") if job else None

    @staticmethod
    def launch(record, due, catchup, manual=False):
        if _is_matrix_schedule(record):
            return _matrix_launch(record, due, catchup, manual)
        return _schedule_launch(record, due, catchup, manual)

    @staticmethod
    def skipped(record, due, reason, count):
        _schedule_skipped(record, due, reason, count)

    @staticmethod
    def channel_ready():
        return _redeliver_channel_ready()

    @staticmethod
    def redeliver(record, item):
        return _schedule_redeliver(record, item)

    @staticmethod
    def redelivered(record, item, kind, value):
        _schedule_redelivered(record, item, kind, value)


def _redeliver_channel_ready():
    """fs_ready with a connected file channel: the box is unlocked, present, and the
    ViVeSecBox holds the ws-fs channel."""
    if STORAGE.is_locked() or _PRESENCE_LOST[0]:
        return False
    connected = getattr(WSFS, "connected", None)
    return bool(connected()) if callable(connected) else False


def _schedule_redeliver(record, item):
    """Send a scheduled run's stored result to its ViVeSecBox drive again, in the name
    of the schedule's user, with its rights checked now as at a launch: a locked
    user or a target no longer granted gives up (the copy stays for download), an
    unanswered check or a down channel tries again. (kind, value) for the runner."""
    user, drive = record["user"], record["drive"]
    try:
        job = JOBS.get(user, drive, item["job_id"])
    except ValueError:
        job = None
    if job is None:
        return task_schedule.GAVE_UP, "job_gone"
    stored = str(item.get("stored") or "")
    content = FILES.get(user, drive, stored) if stored else None
    if content is None:
        return task_schedule.GAVE_UP, "stored_gone"
    principal = None
    if _schedule_is_local(record):
        try:
            principal = _schedule_principal(record)
        except authlink.LinkError:
            return task_schedule.RETRY, "lifecycle_unavailable"
        if principal.get("state") != "active":
            return task_schedule.GAVE_UP, task_schedule.USER_LOCKED
    caller = _schedule_caller(record, principal)
    state = _user_locked(user, *caller.keys())
    if state == "unavailable":
        return task_schedule.RETRY, "lifecycle_unavailable"
    if state:
        return task_schedule.GAVE_UP, task_schedule.USER_LOCKED
    target = corpus.norm(str(item.get("target") or ""))
    try:
        granted = _schedule_granted(dict(record, target=target), principal)
    except drive_probe.ChannelDown:
        return task_schedule.RETRY, task_schedule.SOURCE_UNAVAILABLE
    if not target or corpus.is_local(target) or target not in granted:
        sys.stderr.write("[adapter] schedule %s of %s: the target of run %s is no longer "
                         "granted -> not sent again\n"
                         % (record["schedule_id"], user, item["job_id"]))
        return task_schedule.GAVE_UP, task_schedule.OUT_OF_SCOPE
    if principal is not None:
        box_user = caller.vvs_user
    else:
        box_user = (job.get("request") or {}).get("box_user") or \
            (record.get("request") or {}).get("box_user") or user
    if not box_user:
        return task_schedule.GAVE_UP, "no-channel"
    try:
        reply = _put_to_drive(box_user, target, stored, content)
    except wsfs.ChannelError:
        return task_schedule.RETRY, "no-channel"
    if reply.get("path"):
        FILES.delete(user, drive, stored)
        return task_schedule.SAVED, reply["path"]
    return task_schedule.GAVE_UP, reply.get("error") or "unknown"


def _schedule_redelivered(record, item, kind, value):
    """Write a try of sending a stored result again into its run's job: on success
    the run and its save turn `saved` (the list shows where); `redeliver` keeps the
    tries and why it was given up."""
    user, drive, job_id = record["user"], record["drive"], item["job_id"]
    try:
        job = JOBS.get(user, drive, job_id)
    except ValueError:
        job = None
    if job is None:
        return
    now = time.time()
    run = dict(job.get("schedule_run") or {})
    redeliver = dict(run.get("redeliver") or {}, stored=item.get("stored"),
                     target=item.get("target"), attempts=int(item.get("attempts") or 0))
    changes = {}
    if kind == task_schedule.SAVED:
        redeliver.update(saved_at=now, last_error=None)
        run.update(outcome="saved", path=value, reason=None)
        saves, entry = [], None
        for save in job.get("task_saves") or []:
            if entry is None and save.get("schedule_id") and not save.get("transferred") \
                    and save.get("name") == item.get("stored"):
                save = entry = dict(save, transferred=True, path=value, reason=None,
                                    redelivered=now)
            saves.append(save)
        changes["task_saves"] = saves
        if entry is not None:
            _save_event(user, drive, job, {"path": value}, entry)
        sys.stderr.write("[adapter] schedule %s of %s: run %s sent to the drive (try %d)\n"
                         % (record["schedule_id"], user, job_id, redeliver["attempts"]))
    elif kind == task_schedule.GAVE_UP:
        redeliver["gave_up"] = value
        sys.stderr.write("[adapter] schedule %s of %s: run %s not sent again: %s\n"
                         % (record["schedule_id"], user, job_id, value))
    else:
        redeliver["last_error"] = value
    run["redeliver"] = redeliver
    JOBS.update(user, drive, job_id, schedule_run=run, **changes)
    last = record.get("last") or {}
    if last.get("job_id") == job_id:
        SCHEDULES.update(user, drive, record["schedule_id"],
                         last=dict(last, outcome=run.get("outcome"), path=run.get("path"),
                                   reason=run.get("reason"), redeliver=redeliver))


_SCHEDULE_LOCK = threading.RLock()


def _schedule_recalculate():
    """The calendar of working days changed: the next deadline of every waiting
    schedule whose rule depends on it (`holiday`, a first / last working day) is taken
    again. How many moved."""
    now, moved = time.time(), 0
    with _SCHEDULE_LOCK:
        for record in SCHEDULES.all():
            rule = record.get("recurrence") or {}
            current = record.get("next_due")
            if record.get("state") != task_schedule.STATE_ACTIVE or not current \
                    or current <= now or not (rule.get("holiday") or rule.get("workday")):
                continue
            due = recurrence.next_due(rule, now, BOX_TZ, runs=int(record.get("runs") or 0))
            if due is not None and due != current:
                SCHEDULES.update(record["user"], record["drive"], record["schedule_id"],
                                 next_due=due)
                moved += 1
    return moved
# A stored result's first try to its drive again: after the run's job is written.
REDELIVER_FIRST_DELAY = 60.0


def _schedule_runner():
    """The runner over the box's schedules; a round and a "Run now" share one lock."""
    return task_schedule.Runner(SCHEDULES, _ScheduleHooks(), SCHEDULE, BOX_TZ,
                                lock=_SCHEDULE_LOCK)


def _schedule_loop():
    while True:
        time.sleep(task_schedule.TICK_SECONDS)
        if not _schedule_on() or STORAGE.is_locked() or _PRESENCE_LOST[0]:
            continue
        try:
            _schedule_runner().tick()
        except Exception as e:  # noqa: BLE001 -- the loop must keep running
            sys.stderr.write("[adapter] schedule round failed: %s\n" % e)
        try:
            _schedule_runner().redeliver()
        except Exception as e:  # noqa: BLE001 -- the loop must keep running
            sys.stderr.write("[adapter] schedule redelivery round failed: %s\n" % e)


def _schedule_notes(report, request):
    """The report says it is a scheduled run, and how its periods moved."""
    lang = report.get("lang") or "en"
    due = request.get("schedule_due")
    notes = []
    if due:
        notes.append(task_report.phrase("scheduled_run", lang,
                                        date=recurrence.local_text(due, BOX_TZ),
                                        zone=BOX_TZ_NAME))
    shifts = request.get("schedule_shift") or []
    if shifts:
        notes.append(task_report.phrase("scheduled_shift", lang, shifts=", ".join(
            "%s \u2192 %s" % (old, new) for old, new in shifts)))
    report["assumptions"] = notes + list(report.get("assumptions") or [])


def _schedule_writer(caller):
    """Whether a scheduled run may write into a local room: the rights of the linked
    local account (or of the web account itself), as /ui/task/save checks them."""
    if not caller.local and INTEGRATION != integration.MODE_STANDALONE \
            and _vvs_account(caller) is None:
        return False
    return drivestore.may_write(STORE_WRITERS, _app_access(caller))


def _schedule_may_write(record):
    """Whether a run's result may be written into a local room when it is saved: a
    web account is asked again, and one that cannot be confirmed active writes
    nothing (its result stays for download)."""
    principal = None
    if _schedule_is_local(record):
        try:
            principal = _schedule_principal(record)
        except authlink.LinkError:
            return False
        if principal.get("state") != "active":
            return False
    return _schedule_writer(_schedule_caller(record, principal))


def _box_offset(moment):
    """The box zone's UTC offset in minutes at `moment`: a scheduled run's file is named
    in the zone its times are shown in, whatever the process's own TZ handling."""
    offset = datetime.datetime.fromtimestamp(moment, BOX_TZ).utcoffset()
    return int(offset.total_seconds() // 60) if offset is not None else 0


def _schedule_master(req_scope, access):
    try:
        found = TEMPLATE_LIBRARY.default_master(library_rooms(req_scope.drive_roots, access))
    except Exception as e:  # noqa: BLE001 -- a save never fails for the look of its slides
        sys.stderr.write("[adapter] default slide master not used: %s\n" % e)
        return None
    return found[1] if found else None


def _schedule_log(user, drive, job, kind, summary, access):
    request = job.get("request") or {}
    summary = dict(summary, job_id=job["job_id"], schedule_id=request.get("schedule_id"),
                   task_status=(job.get("result") or {}).get("task_status"))
    return _log_query(user, drive, scope.rebuild(drive, request.get("scope_drives")), kind,
                      request.get("purpose") or {}, request.get("query") or "", summary,
                      access=access)


def _schedule_save(user, drive, job, record, req_scope, access):
    """Save a scheduled run's complete result without a person's approval (D1): the
    schedule's output and target, the report marked as such. (extra job fields,
    outcome info)."""
    request = job.get("request") or {}
    sid = request["schedule_id"]
    output = record.get("output") or office_task.OUTPUT_REPORT
    fmt = record.get("format") if output == office_task.OUTPUT_REPORT else ""
    if output not in office_task.outputs(job):
        # the sample could not be filled this time: the own report instead
        output, fmt = office_task.OUTPUT_REPORT, (record.get("format")
                                                  if record.get("format") in office_task.FORMATS
                                                  else "docx")
    output, fmt = _task_output_choice(job, output, fmt)
    report = (job.get("result") or {}).get("report") or {}
    now = time.time()
    notice = task_report.phrase("scheduled_notice",
                                task_report.report_lang(report.get("lang")),
                                date=recurrence.local_text(now, BOX_TZ))
    writer = _schedule_may_write(record)
    box_user = request.get("box_user")
    content = _task_content(job, output, fmt, None, req_scope, access, box_user,
                            lambda: _schedule_master(req_scope, access), notice=notice)
    name = _case_file_name(office_task.result_name(report.get("title"), fmt,
                                                   offset=_box_offset(now)),
                           request.get("purpose"))
    name = _schedule_file_name(record, name, now, request.get("purpose"),
                               report.get("title") or record.get("title"))
    digest = hashlib.sha256(content).hexdigest()
    if not _schedule_log(user, drive, job, "task:approve", {"ok": True}, access) or \
            not _schedule_log(user, drive, job, "task:save",
                              {"ok": True, "format": fmt, "output": output, "sha256": digest,
                               "size": len(content)}, access):
        raise _SaveRefused(503, {"ok": False, "error": "query log unavailable"})
    target = corpus.norm(request.get("schedule_target") or record.get("target") or drive)
    if _store_holds(target):
        # the target was checked at the launch (a granted drive), not only the drives read
        save_scope = req_scope if req_scope.contains_root(target) else \
            scope.rebuild(drive, list(req_scope.drive_roots) + [target])
        out = _store_save(user, drive, target, name, content, fmt, writer,
                          save_scope, access, folder=record.get("folder"))
    else:
        out = _deliver_file(user, drive, name, content, fmt, box_user, False, target)
    entry = _save_entry(user, out, fmt, output, digest, schedule_id=sid)
    _save_event(user, drive, job, out, entry)
    STORE.event("agent_approve", user, corpus.norm(drive), job=job["job_id"], schedule=sid)
    done = {"outcome": "saved" if out.get("transferred") else "stored",
            "path": out.get("path"), "reason": out.get("reason"), "format": fmt}
    if not out.get("transferred") and out.get("reason") == "no-channel" and box_user \
            and not _store_holds(target) and not corpus.is_local(target):
        # the channel was down: sent again when it is back (_schedule_redeliver)
        done["redeliver"] = {"stored": out.get("name"), "target": target, "attempts": 0}
    return ({"task_approved": {"by": user, "at": now, "schedule_id": sid},
             "task_saves": [entry]}, done)


def _schedule_finished(user, drive, job_id, request, code, payload, req_scope, access):
    """A scheduled run ended: save a complete result, keep the outcome with the job
    and the schedule. The extra fields JOBS.finish writes with the result."""
    sid = request.get("schedule_id")
    due = request.get("schedule_due")
    now = time.time()
    info = {"schedule_id": sid, "due": due, "finished": now,
            "late": bool(due and now > due and not request.get("schedule_manual"))}
    if request.get("schedule_manual"):
        info["manual"] = True
    extra = {}
    status = payload.get("task_status") if code == 200 else None
    record = SCHEDULES.get(user, drive, sid)
    if code != 200:
        info.update(outcome="failed", reason=payload.get("error"))
    elif status == office_agent.DONE and not office_task.open_questions(payload):
        if record is None:
            info.update(outcome="not_saved", reason="schedule_deleted")
        else:
            job = {"job_id": job_id, "request": request, "result": payload, "status": "done"}
            try:
                extra, done = _schedule_save(user, drive, job, record, req_scope, access)
                info.update(done)
            except _SaveRefused as e:
                info.update(outcome="not_saved", reason=e.body.get("error"))
            except Exception as e:  # noqa: BLE001 -- the run's result stays for a manual save
                sys.stderr.write("[adapter] schedule %s: the result was not saved: %s\n"
                                 % (sid, e))
                info.update(outcome="not_saved", reason="error")
    elif status == office_agent.PARTIAL:
        info["outcome"] = "partial"
    elif status == office_agent.QUESTION or (status == office_agent.DONE
                                               and office_task.open_questions(payload)):
        info["outcome"] = "question"
    else:
        info.update(outcome="failed", reason=status)
    if (request.get("purpose") or {}).get("case_ref"):
        info["case_ref"] = request["purpose"]["case_ref"]
    extra["schedule_run"] = info
    extra.update(_schedule_notice(record, info.get("outcome")))
    if record is not None:
        started = (JOBS.get(user, drive, job_id) or {}).get("started")
        durations = list(record.get("durations") or [])
        if code == 200 and isinstance(started, (int, float)) and now > started:
            durations = (durations + [round(now - started, 1)])[-task_schedule.HISTORY:]
        changes = {"durations": durations, "last": dict(info, job_id=job_id, at=now)}
        with _SCHEDULE_LOCK:
            if info.get("redeliver"):
                fresh = SCHEDULES.get(user, drive, sid) or record
                # first try a minute later: the job's save is written after this
                changes["redeliver"] = list(fresh.get("redeliver") or []) + [dict(
                    info["redeliver"], job_id=job_id, since=now,
                    next_at=now + REDELIVER_FIRST_DELAY)]
            SCHEDULES.update(user, drive, sid, **changes)
    return extra


def _pause_schedules(keys, reason):
    """A locked or deleted user's schedules stop (lifecycle)."""
    keys = {key for key in keys if key}
    paused = 0
    for record in SCHEDULES.all():
        request = record.get("request") or {}
        if record.get("state") == task_schedule.STATE_ACTIVE and (
                record.get("user") in keys or request.get("box_user") in keys):
            SCHEDULES.update(record["user"], record["drive"], record["schedule_id"],
                             state=task_schedule.STATE_PAUSED, paused_reason=reason)
            paused += 1
    return paused


def _schedule_from_job(user, drive, job, output, fmt, target):
    """The task part of a schedule of the approved `job`: its request (never the
    conversation), its output (default: what was last saved, else the filled sample
    or the own DOCX report) and its target (default: where it was last saved, else
    the task's drive). _SaveRefused for an output the task cannot give."""
    request = job.get("request") or {}
    saves = [entry for entry in job.get("task_saves") or [] if not entry.get("schedule_id")]
    last = saves[-1] if saves else {}
    output, fmt = _task_output_choice(job, output or last.get("output"),
                                      fmt or last.get("format"))
    available = office_task.outputs(job)
    if available and output not in available:
        raise _SaveRefused(409, {"ok": False, "error": "output_unavailable", "output": output,
                                 "outputs": available})
    target = target or (corpus.drive_root_of_path(corpus.norm(last["path"]))
                        if last.get("transferred") and last.get("path") else None) or drive
    return {"job_id": job["job_id"],
            "title": str(request.get("task_title") or request.get("query") or "")[
                :office_task.MAX_QUERY_CHARS],
            "request": dict({key: request[key] for key in _SCHEDULE_KEEP if key in request},
                            query=_schedule_query(user, drive, job)),
            "template_created": job.get("created"),
            "template_seconds": max(0.0, float(job.get("finished") or 0)
                                    - float(job.get("started") or 0)),
            "output": output, "format": fmt, "target": corpus.norm(str(target))}


def _task_lineage(user, drive, job):
    """The ids of a task and of the tasks it continues (an answer) or refines."""
    ids, current = [], job
    while current is not None and current.get("job_id") not in ids and len(ids) < 50:
        ids.append(current.get("job_id"))
        request = current.get("request") or {}
        parent = request.get("continues") or request.get("refines")
        try:
            current = JOBS.get(user, drive, parent) if parent else None
        except ValueError:
            current = None
    return ids


PREVIEW_RUNS = 5


def _schedule_rule(raw, runs=0):
    """(rule, first deadline from now) of a request's recurrence; RuleError when it is
    not a valid rule, or no run of it lies ahead (a date in the past, an end passed)."""
    rule = recurrence.parse(raw)
    due = recurrence.next_due(rule, time.time(), BOX_TZ, runs=runs)
    if due is None:
        raise recurrence.RuleError("recurrence", "the rule has no run ahead")
    return rule, due


def _schedule_preview(record, due):
    """What the run due at `due` asks (its periods moved) and when it starts."""
    query, _, _, shifts = _schedule_shift(record, due)
    lead = task_schedule.lead_seconds(record, SCHEDULE)
    day = datetime.datetime.fromtimestamp(due, BOX_TZ)
    return {"ok": True, "query": query, "shifts": [list(pair) for pair in shifts],
            "next_due": due, "next_due_local": recurrence.local_text(due, BOX_TZ),
            "next_start": due - lead, "next_start_local": recurrence.local_text(due - lead,
                                                                                BOX_TZ),
            "run_date": day.strftime("%Y-%m-%d"), "run_weekday": day.weekday(),
            "timezone": BOX_TZ_NAME}


def _schedule_view(record, lang=None):
    """The caller's view of one schedule."""
    request = record.get("request") or {}
    due = record.get("next_due")
    lead = task_schedule.lead_seconds(record, SCHEDULE)
    return {"schedule_id": record["schedule_id"], "title": record.get("title"),
            "query": request.get("query") or record.get("title"),
            "items": list(request.get("items") or []),
            "recurrence": record.get("recurrence"), "state": record.get("state"),
            "paused_reason": record.get("paused_reason"),
            "next_due": due, "next_due_local": recurrence.local_text(due, BOX_TZ) if due else None,
            "next_start": due - lead if due else None,
            "next_start_local": recurrence.local_text(due - lead, BOX_TZ) if due else None,
            "timezone": BOX_TZ_NAME, "output": record.get("output"),
            "format": record.get("format"), "target": record.get("target"),
            "job_id": record.get("job_id"), "created": record.get("created"),
            "last": record.get("last"), "runs": int(record.get("runs") or 0),
            "ended_reason": record.get("ended_reason"),
            "pending_job": (record.get("pending") or {}).get("job_id"),
            "retry_reason": record.get("retry_reason"),
            "kind": "matrix" if _is_matrix_schedule(record) else "office",
            "folder": record.get("folder") or "",
            "name_template": record.get("name_template") or "",
            "notify": _schedule_notify(record),
            "case_run": record.get("case_run"), "case_ref": record.get("case_ref"),
            "paused_by": PEOPLE.display(record.get("paused_by"))}


# -- the output, the case number and the notice of a run (Office and Matrix) --------
MATRIX_KIND = "matrix"
# The answer formats a Matrix schedule saves (docgen renders them from the text).
MATRIX_FORMATS = ("docx", "pdf", "pptx", "md")
# A scheduled Matrix run reads no conversation and writes none: its turn goes to a
# thread that does not exist (conversations.record keeps nothing for it).
MATRIX_RUN_THREAD = "~schedule"


def _is_matrix_schedule(record):
    return (record or {}).get("kind") == MATRIX_KIND


def _schedule_notify(record):
    """The outcomes a schedule notifies about; all of them for a record without a
    valid list (an older one)."""
    try:
        return schedule_output.clean_notify((record or {}).get("notify"))
    except schedule_output.OutputError:
        return list(schedule_output.NOTIFY)


def _schedule_notice(record, outcome):
    """The job fields of a run's end: a run whose kind of outcome the schedule does
    not notify about (`notify`, schedule_output.py) is marked seen, so it raises no
    "new" mark nor a browser notice."""
    wanted = _schedule_notify(record)
    if schedule_output.notify_kind(outcome) in wanted:
        return {}
    return {"seen_ts": time.time()}


def _schedule_file_name(record, name, now, bound, title):
    """A run's file name by the schedule's template (schedule_output.render_name),
    else `name` (the box's own)."""
    made = schedule_output.render_name(
        record.get("name_template") or "", schedule_output.extension(name),
        datetime.datetime.fromtimestamp(now, BOX_TZ), (bound or {}).get("case_ref"), title)
    return made or name


def _schedule_case_ref(record):
    """The case number of one run by the schedule's `case_run` (None: the request's
    own): "same" keeps the schedule's number (issued at the first run when it has
    none, then kept in the record), "new" issues one for this run. Raises
    casenum.CaseNumberError / OSError."""
    policy = record.get("case_run")
    if not policy:
        return None
    previous = record.get("case_ref") if policy == "same" else None
    ref = case_ref_for_run(record["user"], policy, previous)
    if policy == "same" and ref and ref != previous:
        SCHEDULES.update(record["user"], record["drive"], record["schedule_id"], case_ref=ref)
        record["case_ref"] = ref
    return ref


def _schedule_case_purpose(record, request):
    """Put the run's case number into its request's purpose (issued now, when the
    run starts); None, or the runner's (kind, reason) when it cannot be had: a box
    without numbering skips the run, a register that cannot be written tries again."""
    if not record.get("case_run"):
        return None
    try:
        ref = _schedule_case_ref(record)
    except casenum.CaseNumberError as e:
        sys.stderr.write("[adapter] schedule %s: no case number: %s\n"
                         % (record["schedule_id"], e))
        if e.code == "numbering_off":
            return task_schedule.SKIP, "case_number_unavailable"
        return task_schedule.RETRY, "case_number_unavailable"
    except OSError as e:
        sys.stderr.write("[adapter] schedule %s: case register: %s\n" % (record["schedule_id"], e))
        return task_schedule.RETRY, "case_number_unavailable"
    if not ref:
        return task_schedule.SKIP, "case_number_unavailable"
    request["purpose"] = dict(request.get("purpose") or {}, case_ref=ref)
    return None


def _schedule_case_check(case_run):
    """None when `case_run` can be used on this app, else the refusal's body: case
    numbers must be asked (purpose mode, the case field) and "new" needs numbering."""
    if not case_run:
        return None
    config = _purpose()
    if config["mode"] == "off" or "case_ref" not in purpose.offered(config):
        return {"ok": False, "error": "case_numbers_off", "field": "case_run"}
    if case_run == "new" and (_case_numbering() is None or _case_register() is None):
        return {"ok": False, "error": "case_numbering_off", "field": "case_run"}
    return None


def _schedule_case_offered():
    """Whether the dialog may offer the case-number rule ("same" / "new")."""
    config = _purpose()
    if config["mode"] == "off" or "case_ref" not in purpose.offered(config):
        return []
    return ["same", "new"] if _case_numbering() is not None and _case_register() is not None \
        else ["same"]


# -- Matrix schedules ------------------------------------------------------------------
# In the Matrix (standalone mode) a finished background task of the task list (a quick
# action, a full analysis, a question run as a task) runs again by a rule. Its "drive"
# is the room of the task (the store key, as for its jobs), its saving the room's own
# file store (_store_save): the answer as a document in a folder of a room. The user
# is a local account of the auth service: at every run the box asks its state and
# rooms (/auth/link/principal, the principal key) -- a locked account or a room no
# longer granted pauses the schedule, an auth service that cannot answer tries again,
# never a grant (fail closed). The run waits in the heavy queue (the GPU gate's "task"
# class) and reads no conversation.

def _matrix_principal(record):
    """The account as the auth service knows it now; authlink.LinkError otherwise."""
    if not LINK.enabled:
        raise authlink.LinkError(503, "link_unavailable")
    return LINK.principal(str(record["user"]))


def _matrix_caller(record, principal):
    """Whom a Matrix run acts as: the account's roles, groups and rooms now."""
    account = principal if (principal or {}).get("state") == "active" else {}
    return identity.Identity(record["user"], identity.SOURCE_TOKEN,
                             groups=account.get("groups"), roles=account.get("roles"),
                             drives=tuple(account.get("drives") or ()),
                             vvs_user=account.get("vvs_user"))


def _matrix_granted(caller):
    """The rooms the account may read now (its token's drives, as a request has them)."""
    roots = scope.granted_drives(**_scope_sources({}, caller.user, caller))[0]
    return {corpus.norm(root) for root in roots or ()}


def _matrix_check(record):
    """(caller, granted rooms) of a run, or the runner's (kind, reason): the account
    locked or gone pauses, a room of the task or the target no longer granted
    pauses, an unanswered check tries again."""
    try:
        principal = _matrix_principal(record)
    except authlink.LinkError:
        return None, (task_schedule.RETRY, "lifecycle_unavailable")
    if principal.get("state") != "active":
        sys.stderr.write("[adapter] schedule %s of %s: the account is %s -> paused\n"
                         % (record["schedule_id"], record["user"], principal.get("state")))
        return None, (task_schedule.PAUSE, task_schedule.USER_LOCKED)
    caller = _matrix_caller(record, principal)
    state = _user_locked(record["user"])
    if state == "unavailable":
        return None, (task_schedule.RETRY, "lifecycle_unavailable")
    if state:
        return None, (task_schedule.PAUSE, task_schedule.USER_LOCKED)
    granted = _matrix_granted(caller)
    roots = [corpus.norm(root) for root in (record.get("request") or {}).get("scope_drives") or []]
    target = corpus.norm(record.get("target") or "")
    if not roots or not target or any(root not in granted for root in roots + [target]):
        sys.stderr.write("[adapter] schedule %s of %s: a room is no longer granted -> paused\n"
                         % (record["schedule_id"], record["user"]))
        return None, (task_schedule.PAUSE, task_schedule.OUT_OF_SCOPE)
    return (caller, granted), None


def _matrix_launch(record, due, catchup, manual=False):
    """Queue one run of a Matrix schedule: (task_schedule.LAUNCHED, job_id), or why not."""
    user, drive, sid = record["user"], record["drive"], record["schedule_id"]
    checked, refused = _matrix_check(record)
    if refused is not None:
        return refused
    caller, _ = checked
    template = record.get("request") or {}
    roots = [corpus.norm(root) for root in template.get("scope_drives") or []]
    req_scope = scope.rebuild(drive, roots)
    files = [str(path) for path in template.get("files") or []]
    if any(not req_scope.contains_path(corpus.norm(path)) for path in files):
        return task_schedule.PAUSE, task_schedule.OUT_OF_SCOPE
    request = {key: template.get(key) for key in ("query", "top_k", "lang", "action", "mode",
                                                   "params", "agent", "profile")}
    request.update(files=files, scope_drives=roots, origin="background",
                   access=_access_of(caller).to_dict(), purpose=dict(template.get("purpose") or {}),
                   conversation_id=None, task_title=record.get("title"), schedule_id=sid,
                   schedule_due=due, schedule_catchup=bool(catchup),
                   schedule_manual=bool(manual), schedule_target=record.get("target"))
    refused = _schedule_case_purpose(record, request)
    if refused is not None:
        return refused
    job_id = uuid.uuid4().hex
    JOBS.create(job_id, user, drive, request)
    try:
        HEAVY_SCHEDULER.submit(job_id, user, drive, (job_id, user, drive),
                               worker=_matrix_run_worker)
    except scheduler.QueueFull:
        JOBS.cancel_queued(user, drive, job_id)
        JOBS.delete(user, drive, job_id)
        return task_schedule.RETRY, task_schedule.QUEUE_FULL
    sys.stderr.write("[adapter] schedule %s of %s: run %s queued (due %s%s)\n" % (
        sid, user, job_id, recurrence.local_text(due, BOX_TZ), ", catch-up" if catchup else ""))
    return task_schedule.LAUNCHED, job_id


def _matrix_run_worker(job_id, user, drive, cancel_event=None):
    def report(state):
        JOBS.update(user, drive, job_id, gpu_wait=state)
    with gpu_gate.report_wait(report):
        _matrix_run(job_id, user, drive, cancel_event)


def _matrix_run(job_id, user, drive, cancel_event=None):
    """One run of a Matrix schedule: the answer to the stored request, without a
    conversation; logged with the run's purpose (its case number); a complete answer
    is saved to the schedule's room (_matrix_finished)."""
    if _user_locked(user):
        JOBS.finish(user, drive, job_id, 499, {"ok": False, "error": "user access locked"})
        return
    if JOBS.start(user, drive, job_id) is None:
        return
    job = JOBS.get(user, drive, job_id) or {}
    request = job.get("request") or {}
    req_scope = scope.rebuild(drive, request.get("scope_drives"))
    access = acl.Access.from_dict(request.get("access")) or ACL.access_for(user, None, None)
    query = request.get("query") or ""
    action = request.get("action")
    try:
        payload = _answer(user, drive, query, request.get("top_k") or 4, request.get("lang"),
                          action, request.get("mode"), request.get("files") or [],
                          request.get("params") or {}, request.get("agent"), [], cancel_event,
                          lambda chars, tokens: JOBS.progress(user, drive, job_id, chars, tokens),
                          req_scope, request.get("profile") or "grounded",
                          MATRIX_RUN_THREAD + "-" + str(request.get("schedule_id") or ""),
                          access=access, job_id=job_id,
                          stage_callback=lambda phase, done, total: JOBS.stage(
                              user, drive, job_id, phase, done, total),
                          thread_scope=MATRIX_RUN_THREAD)
        code = 200
    except llm.GenerationCancelled as e:
        code, payload = 499, {"ok": False, "error": str(e)}
    except RagError as e:
        code, payload = e.status, e.body
    except Exception as e:  # noqa: BLE001
        code, payload = 500, {"ok": False, "error": str(e)}
    payload = payload if isinstance(payload, dict) else {"ok": False, "error": "no answer"}
    bound = request.get("purpose") or {}
    summary = dict(_answer_summary(payload), status=code,
                   schedule_id=request.get("schedule_id"))
    if not _log_query(user, drive, req_scope, action or "ask", bound, query, summary,
                      access=access) and code == 200:
        code, payload = 503, {"ok": False, "error": "query log unavailable"}
    extra = _matrix_finished(user, drive, job_id, request, code, payload, req_scope, access)
    JOBS.finish(user, drive, job_id, code, payload, **extra)


def _answer_sources(payload):
    """The source list of a saved answer (docgen.clean_sources) from its citations."""
    out = []
    for citation in payload.get("citations") or []:
        ref, path = citation.get("ref"), citation.get("path") or ""
        label = citation.get("title") or path.rstrip("/").rsplit("/", 1)[-1]
        if isinstance(ref, int) and label:
            source = {"rank": ref, "label": label}
            if path:
                source["where"] = path
            if isinstance(citation.get("page_number"), int):
                source["page"] = citation["page_number"]
            out.append(source)
    return docgen.clean_sources(out)


def _matrix_save(user, drive, job_id, request, payload, record, req_scope):
    """Save a complete answer of a Matrix run into the schedule's room: the account
    checked again now (a locked one or a room no longer granted saves nothing, the
    run's result stays in the list), the folder and the name of the schedule. The
    outcome fields of the run."""
    checked, refused = _matrix_check(record)
    if refused is not None:
        raise _SaveRefused(403, {"ok": False, "error": refused[1]})
    caller, _ = checked
    access = _access_of(caller)
    sid = record["schedule_id"]
    target = corpus.norm(record.get("target") or "")
    fmt = record.get("format") if record.get("format") in MATRIX_FORMATS else "docx"
    bound = request.get("purpose") or {}
    title = record.get("title") or ""
    now = time.time()
    lang = payload.get("lang") or request.get("lang") or llm.detect_lang(title)
    # the document says it was made by a schedule, without a person reviewing it
    notice = task_report.phrase("scheduled_notice", task_report.report_lang(lang),
                                date=recurrence.local_text(now, BOX_TZ))
    text = "> *%s*\n\n%s" % (notice, docgen.drop_preamble(payload.get("answer") or ""))
    content, fmt = docgen.render(text, fmt, title=title,
                                 frame=TEMPLATES.docx_frame(),
                                 lang=docgen.normalize_lang(lang), answer=True,
                                 master=_schedule_master(req_scope, access) if fmt == "pptx"
                                 else None,
                                 logo=_company_logo(), sources=_answer_sources(payload),
                                 slogan=_company_slogan(docgen.normalize_lang(lang)))
    name = _case_file_name(office_task.result_name(title, fmt, offset=_box_offset(now)), bound)
    name = _schedule_file_name(record, name, now, bound, title)
    digest = hashlib.sha256(content).hexdigest()
    save_scope = req_scope if req_scope.contains_root(target) else \
        scope.rebuild(drive, list(req_scope.drive_roots) + [target])
    if not _log_query(user, drive, save_scope, "task:save", bound, request.get("query") or "",
                      {"ok": True, "format": fmt, "sha256": digest, "size": len(content),
                       "job_id": job_id, "schedule_id": sid}, access=access):
        raise _SaveRefused(503, {"ok": False, "error": "query log unavailable"})
    writer = drivestore.may_write(STORE_WRITERS, _app_access(caller))
    out = _store_save(user, drive, target, name, content, fmt, writer, save_scope, access,
                      folder=record.get("folder"))
    STORE.event("schedule_result", user, out.get("path") or target, job=job_id, schedule=sid,
                format=fmt, sha256=digest, transferred=bool(out.get("transferred")),
                reason=out.get("reason"))
    return {"outcome": "saved" if out.get("transferred") else "stored",
            "path": out.get("path"), "reason": out.get("reason"), "format": fmt,
            "name": out.get("name"), "download": out.get("download")}


def _matrix_finished(user, drive, job_id, request, code, payload, req_scope, access):
    """A Matrix run ended: save a complete answer, keep the outcome with the job and
    the schedule, mark it seen when its kind is not notified. The extra job fields."""
    sid = request.get("schedule_id")
    due = request.get("schedule_due")
    now = time.time()
    info = {"schedule_id": sid, "due": due, "finished": now,
            "late": bool(due and now > due and not request.get("schedule_manual"))}
    if request.get("schedule_manual"):
        info["manual"] = True
    if (request.get("purpose") or {}).get("case_ref"):
        info["case_ref"] = request["purpose"]["case_ref"]
    record = SCHEDULES.get(user, drive, sid)
    if code != 200 or not payload.get("ok"):
        info.update(outcome="failed", reason=payload.get("error"))
    elif payload.get("clarify") or not str(payload.get("answer") or "").strip():
        # a question back, or no answer: nothing is saved without the user
        info["outcome"] = "partial"
    elif record is None:
        info.update(outcome="not_saved", reason="schedule_deleted")
    else:
        try:
            info.update(_matrix_save(user, drive, job_id, request, payload, record, req_scope))
        except _SaveRefused as e:
            info.update(outcome="not_saved", reason=e.body.get("error"))
        except Exception as e:  # noqa: BLE001 -- the run's answer stays in the list
            sys.stderr.write("[adapter] schedule %s: the result was not saved: %s\n" % (sid, e))
            info.update(outcome="not_saved", reason="error")
    extra = {"schedule_run": info}
    extra.update(_schedule_notice(record, info["outcome"]))
    if record is not None:
        started = (JOBS.get(user, drive, job_id) or {}).get("started")
        durations = list(record.get("durations") or [])
        if code == 200 and isinstance(started, (int, float)) and now > started:
            durations = (durations + [round(now - started, 1)])[-task_schedule.HISTORY:]
        with _SCHEDULE_LOCK:
            SCHEDULES.update(user, drive, sid, durations=durations,
                             last=dict(info, job_id=job_id, at=now))
    sys.stderr.write("[adapter] schedule %s of %s: run %s %s\n"
                     % (sid, user, job_id, info["outcome"]))
    return extra


def _matrix_template(job):
    """The request a Matrix schedule repeats, from a finished background task of the
    list; None when the job is not one (an office task, a person summary, a chat
    question, an unfinished or failed one)."""
    request = job.get("request") or {}
    result = job.get("result") or {}
    if request.get("kind") or (request.get("origin") or "chat") != "background" \
            or job.get("status") != "done" or not result.get("ok") \
            or not str(request.get("query") or "").strip():
        return None
    template = {key: request.get(key) for key in ("query", "top_k", "lang", "action", "mode",
                                                   "params", "agent", "profile")}
    template.update(files=list(request.get("files") or []),
                    scope_drives=list(request.get("scope_drives") or []),
                    purpose=dict(request.get("purpose") or {}))
    return template


# -- a task without a named folder (E30 A8b) -----------------------------------------
# A chat message the recogniser takes for a task is answered with a proposal of
# files; nothing runs until the user starts it (/ui/task/start), on the A8 path.
# The pending proposals live in memory for as long as a finished job is kept.
PROPOSALS = office_suggest.ProposalStore(JOBS.retention_seconds)


def _suggest_chat(system, user):
    """The recogniser's one model call: short, JSON, and "task" work on the
    machine gate, so it does not count as a chat; alone on the model server, as the
    task's own calls (34/1). ModelOff when there is no model to ask."""
    if llm.GENERATE == "off" or (llm.GENERATE == "auto" and not llm._ollama_up()):
        raise office_suggest.ModelOff("model generation is not available")
    num_predict = office_suggest.NUM_PREDICT
    if llm.thinking_on():
        num_predict += office_agent.THINK_NUM_PREDICT
    with gpu_gate.work_class("task"), gpu_gate.exclusive():
        content, _, _ = llm._chat(system, user, timeout=OFFICE_TASK["suggest_seconds"],
                                  stream=False, num_predict=num_predict,
                                  response_format="json")
    return content


# The recogniser's model (the tests replace it).
SUGGEST_MODEL = _suggest_chat


def _suggest_files(req_scope, access, named=()):
    """Every file of the scope the caller may see, without hidden and lock
    files and our own earlier outputs (the tasks' result folder, the box's
    save folder) and what the drive marks as not a source (AC9) unless the
    user named them: what a proposal can name."""
    check = _visible(access)
    result_folder = OFFICE_TASK["result_folder"]
    named = [corpus.norm(path).rstrip("/") for path in named]
    out = set()
    for root in req_scope.drive_roots:
        for meta in MIRROR.find(root, "", files_only=True, limit=office_suggest.SCAN_LIMIT,
                                visible=check):
            path = meta.get("path") or ""
            if (req_scope.contains_path(path) and not workpack.invalid(path)
                    and not workpack.is_hidden(path)
                    and (not workpack.not_a_source(path, result_folder, req_scope.drive_roots)
                         or any(workpack.under(path, item) for item in named))):
                out.add(path)
    return sorted(out)


def _suggest_passages(query, req_scope, access, within=None):
    """The content search of a request for office_suggest.propose:
    {content_paths, content_scores, content_foreign} (AK13: each passage's vector
    score and whether it is written in another language than the request), its
    passages kept to the files of `within` when given. A search that fails gives
    none (the proposal goes by the file names)."""
    out = {"content_paths": [], "content_scores": None, "content_foreign": None,
           "content_texts": None, "subject_passages": [],
           "subject_tables": [],
           "asked_language": llm.detect_lang(query) or None}
    body = {"corpus_id": req_scope.corpus_id, "tenant_id": TENANT_ID,
            "corpus_ids": list(req_scope.corpus_ids), "question": query,
            "top_k": office_suggest.CONTENT_TOP_K,
            "max_context_tokens": office_suggest.CONTENT_TOKENS,
            "access": access.as_rag()}
    try:
        res = rag_post_json("/rag/search_context", body)
    except (RagError, OSError, ValueError) as e:
        sys.stderr.write("[adapter] task proposal: content search failed: %s\n" % e)
        return out
    contexts = [c for c in _visible_contexts(res.get("contexts") or [], access)
                if c.get("source_path") and req_scope.contains_path(c["source_path"])
                and (within is None or c["source_path"] in within)]
    if CROSS_LINGUAL:
        cross = cross_lingual.prepare(query, contexts, llm.detect_lang(query),
                                      llm.detect_lang, llm.translate_query)
        if cross.get("alternates"):
            try:
                # The request is foreign to the corpus's dominant language. Search its
                # translated words as the main query; sending the original as only an
                # alternate let generic English/German documents outrank the actual
                # corpus by exact-word hits (AM2).
                res = rag_post_json("/rag/search_context",
                                    dict(body, question=cross["alternates"][0]))
                contexts = [c for c in _visible_contexts(res.get("contexts") or [], access)
                            if c.get("source_path")
                            and req_scope.contains_path(c["source_path"])
                            and (within is None or c["source_path"] in within)]
            except (RagError, OSError, ValueError) as e:
                sys.stderr.write("[adapter] task proposal: translated search failed: %s\n"
                                 % e)
    subject = _subject_passages(query, req_scope, access, within)
    subject_tables = []
    if office_suggest.computing(query):
        tables = [item for item in subject
                  if workpack.extension(item[0]) in office_suggest.TABLE_EXTENSIONS]
        if tables:
            best_subject = max(float(item[2] or 0.0) for item in tables)
            best_content = max(
                [float(context.get("score") or 0.0) for context in contexts] or [0.0])
            held = {context.get("source_path") for context in contexts}
            for path, text, score in tables:
                if path not in held and float(score or 0.0) >= \
                        best_subject - office_suggest.NEAR_SCORE:
                    subject_tables.append(path)
                    contexts.append({"source_path": path, "text": text,
                                     "score": best_content + 0.001,
                                     "chunk_id": "%s#subject" % path})
                    held.add(path)
    out["content_paths"] = [c["source_path"] for c in contexts]
    out["content_scores"] = chat_focus.scores_of(contexts)
    out["content_foreign"] = chat_focus.foreign(query, contexts, llm.detect_lang)
    out["content_texts"] = [c.get("text") or "" for c in contexts]
    out["subject_passages"] = subject
    out["subject_tables"] = list(dict.fromkeys(subject_tables))
    return out


def _subject_passages(query, req_scope, access, within=None):
    """AL9: [(path, text, score)] of a content search for the request's subject words alone
    (office_suggest.subject_query), inside the caller's scope and access, for the
    proposal's word evidence; [] when there are none or the search fails."""
    subject = office_suggest.subject_query(query)
    if not subject:
        return []
    try:
        res = rag_post_json("/rag/search_context",
                            {"corpus_id": req_scope.corpus_id, "tenant_id": TENANT_ID,
                             "corpus_ids": list(req_scope.corpus_ids), "question": subject,
                             "top_k": office_suggest.CONTENT_TOP_K,
                             "max_context_tokens": office_suggest.CONTENT_TOKENS,
                             "access": access.as_rag(), **chat_focus.SEARCH_OPTIONS})
    except (RagError, OSError, ValueError) as e:
        sys.stderr.write("[adapter] task proposal: subject search failed: %s\n" % e)
        return []
    return [(c["source_path"], c.get("text") or "", c.get("score") or 0.0)
            for c in _visible_contexts(res.get("contexts") or [], access)
            if c.get("source_path") and req_scope.contains_path(c["source_path"])
            and (within is None or c["source_path"] in within)]


def _suggest_identified(query, req_scope, access):
    """office_suggest.identified over the caller's scope and ACL (X22): the
    visible files whose text writes a record identifier the request names. A
    failed lookup finds nothing; the file names still count."""
    if not record_pin.identifiers(query):
        return {}

    def match(term):
        res = rag_post_json("/rag/match_chunks",
                            {"corpus_ids": list(req_scope.corpus_ids), "terms": [term],
                             "limit": record_pin.MATCH_LIMIT, "access": access.as_rag()})
        return [c for c in _visible_contexts(res.get("chunks") or [], access)
                if c.get("source_path") and req_scope.contains_path(c["source_path"])]

    try:
        return office_suggest.identified(query, match)
    except (RagError, OSError, ValueError) as e:
        sys.stderr.write("[adapter] task proposal: identifier lookup failed: %s\n" % e)
        return {}


def _suggest_headers(req_scope, access, files):
    """{path: header lines} of the scope's tables among `files` (sheet names and
    column labels, as the RAG indexed them; R-M6). A failed call leaves the
    proposal to the names and the content search."""
    try:
        res = rag_post_json("/rag/table_headers",
                            {"corpus_id": req_scope.corpus_id, "tenant_id": TENANT_ID,
                             "corpus_ids": list(req_scope.corpus_ids),
                             "access": access.as_rag()})
    except (RagError, OSError, ValueError) as e:
        sys.stderr.write("[adapter] task proposal: table headers failed: %s\n" % e)
        return {}
    known = set(files)
    out = {}
    for entry in res.get("documents") or []:
        path = entry.get("path") if isinstance(entry, dict) else None
        headers = entry.get("headers") if isinstance(entry, dict) else None
        if path in known and isinstance(headers, str) and headers:
            out[path] = headers
    return out


def _without_cards(history):
    """The conversation without its proposal cards (R-K9): a card is the box's
    offer of a task, not an answer; its question goes with it."""
    out = []
    for turn in history or []:
        if turn.get("role") == "assistant" and turn.get("proposal_kind") == "card":
            if out and out[-1].get("role") == "user":
                out.pop()
            continue
        out.append(turn)
    return out


def _scope_readable(req_scope, access):
    """Does the caller's scope hold a file the box can read (R-K9)? Then the
    Office chat never asks for an upload."""
    return any(workpack.extension(path) in workpack.READABLE_EXTENSIONS
               for path in _suggest_files(req_scope, access))


def _office_search(req_scope, access, deadline=None, alternates=None):
    """The Office chat's RAG search for the caller: search(question, top_k,
    max_tokens, source_paths) inside its scope and access (empty source_paths:
    the whole scope). `deadline` (time.monotonic()): every search must end by
    then (TimeoutError once it passed). `alternates`: the question in the
    documents' language too (AJ16, cross_lingual.py)."""
    extra = {"alternates": list(alternates)} if alternates else {}

    def search(text, k, tokens, paths):
        bound = {}
        if deadline is not None:
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError("no time left for the search")
            bound = {"timeout": left}
        res = rag_post_json("/rag/search_context",
                            {"corpus_id": req_scope.corpus_id, "tenant_id": TENANT_ID,
                             "corpus_ids": list(req_scope.corpus_ids),
                             "question": text, "top_k": k, "max_context_tokens": tokens,
                             "source_paths": list(paths or []), "evidence_chunk_ids": [],
                             "access": access.as_rag(), **chat_focus.SEARCH_OPTIONS,
                             **extra},
                            **bound)
        return _visible_contexts(res.get("contexts") or [], access)
    return search


def _cross_lingual(question, req_scope, access):
    """AJ16: (retarget, cross) of an Office chat question for chat_focus.retrieve:
    given the passages of its first search, the search that sends the question
    translated into their language too when they are written in another language
    than it (cross_lingual.prepare), else None; `cross` gets {lang, alternates}
    (or {lang, alternates: [], failed} when the translation failed)."""
    cross = {}
    if not CROSS_LINGUAL:
        return None, cross

    def retarget(contexts):
        cross.update(cross_lingual.prepare(question, contexts, llm.detect_lang(question),
                                           llm.detect_lang, llm.translate_query))
        if not cross.get("alternates"):
            return None
        return (_office_search(req_scope, access, alternates=cross["alternates"]),
                cross["alternates"][0])
    return retarget, cross


def _office_chat_contexts(query, question, top_k, req_scope, access, source_paths,
                          lang=None):
    """The passages of an Office chat question (R-K9, chat_focus.retrieve): the
    named or selected files; else the files the question points to by a code
    ("UC11") or a folder name; else the files the proposal's weighing picks from
    a wider search, our own outputs taken out before the cut. Everything inside
    the caller's scope and access; a translation of a file in the answer's
    language `lang` gives way to it (AA9). A question written in another language
    than the passages is searched in theirs too, and a folder's single weak passage
    beside the main folders' gives way (AJ16). ADAPTER_CHAT_TOP_K, when set, replaces
    the request's top_k. Returns (contexts, info)."""
    top_k = OFFICE_CHAT_TOP_K or top_k
    result_folder = OFFICE_TASK["result_folder"]
    roots = list(req_scope.drive_roots)
    named = [str(path) for path in source_paths or () if path]
    files = [] if named else _suggest_files(req_scope, access)
    keep = (lambda path: True) if named else (lambda path: not workpack.not_a_source(
        path or "", result_folder, roots))
    retarget, cross = _cross_lingual(question, req_scope, access)
    naming = query if question == query else "%s\n%s" % (query, question)
    contexts, info = chat_focus.retrieve(
        question, _office_search(req_scope, access), top_k, MAX_CONTEXT_TOKENS, files, roots,
        named=named, keep=keep, headers=lambda: _suggest_headers(req_scope, access, files),
        naming=naming, lang=lang, lang_of=llm.detect_lang, retarget=retarget)
    if cross:
        info["cross_lingual"] = cross
    return contexts, info


def _office_widened(question, top_k, req_scope, access, lang=None, deadline=None,
                    alternates=None):
    """X17: the wide search's passages over the caller's whole scope (its ACL and
    access, never wider), our own outputs left out as on the first search, with the
    first search's `alternates` (AJ16): (contexts, info) of chat_focus.widen; done by
    `deadline` (_office_search)."""
    top_k = OFFICE_CHAT_TOP_K or top_k
    result_folder = OFFICE_TASK["result_folder"]
    roots = list(req_scope.drive_roots)
    contexts, info = chat_focus.widen(
        question, _office_search(req_scope, access, deadline, alternates), top_k,
        MAX_CONTEXT_TOKENS,
        keep=lambda path: not workpack.not_a_source(path or "", result_folder, roots),
        lang=lang, lang_of=llm.detect_lang, files=_suggest_files(req_scope, access),
        roots=roots)
    return [c for c in contexts if not docgen.has_audit(c.get("text"))], info


def _office_boxed(text, lang, office_arg):
    """Is `text` the box's own not-found text or the refusal?"""
    office_lang = lang if lang is not None else llm.ANSWER_LANG
    return text in {llm.office_not_found(code, office_arg["drives"], office_arg.get("folders"))
                    for code in (lang, office_lang)} | {llm.refusal(lang),
                                                        confidence.standard_refusal(lang)}


def _cited(text, contexts):
    """The passage numbers `text` cites ([#n] of one of `contexts`)."""
    return set(re.findall(r"\[#(\d+)\]", text)) & {
        str(position) for position in range(1, len(contexts) + 1)}


def _office_missing(answer, contexts, lang, office_arg):
    """Does an Office chat answer say that the passages do not cover the question
    (the box's not-found text, the refusal, or an uncited "not in the documents")?"""
    text = (answer or "").strip()
    if not text:
        return False
    if _office_boxed(text, lang, office_arg):
        return True
    return not _cited(text, contexts) and office_grounding.admits_missing(
        _without_places(text, office_arg))


def _without_places(text, office_arg):
    """`text` with the drives and folders the box named to the model taken out: "A
    keresés a <drive> <folder> mappában futott, nem talált…" then reads as the
    not-found it is (X39: a long folder path kept the words apart)."""
    names = [str(n) for n in list(office_arg.get("drives") or []) + list(
        office_arg.get("folders") or []) if n]
    for name in sorted(set(names), key=len, reverse=True):
        text = re.sub(r"(?<!\w)%s(?!\w)" % re.escape(name), " ", text, flags=re.IGNORECASE)
    return text


def _focus_unanswered(answer, contexts, lang, office_arg):
    """Is the answer from a weighed focus no answer (X17, X39)? It says the passages do
    not cover the question (_office_missing), or, uncited, it names a focus folder (the
    model's own "I searched in <folder>"). A cited answer stays: it used the focus."""
    text = (answer or "").strip()
    if not text:
        return False
    if _office_boxed(text, lang, office_arg):
        return True
    if _cited(text, contexts):
        return False
    # 41/2 (AD2): an uncited answer that writes the focus passages' own codes (a reply
    # letter with the serial and lot numbers) used the focus; asked again over the whole
    # scope, it took a second whole answer's time. 42/1 (AE1): before its "not in the
    # documents" too: a letter's "a részletes … nem szerepel" is no not-found
    if len(office_grounding.held_codes(text, [c.get("text") for c in contexts])) >= \
            office_grounding.DRAWN_MIN_CODES:
        return False
    if office_grounding.admits_missing(_without_places(text, office_arg)):
        return True
    folded = office_grounding.fold(text)
    return any(office_grounding.fold(name) in folded
               for folder in office_arg.get("folders") or []
               for name in {folder, folder.rsplit("/", 1)[-1]}
               if len(name) >= 3 and not name.isdigit())


def _swap_contexts(contexts, old, new):
    """`contexts` with the passages of `old` replaced by `new` in their place (the
    graph facts before them and the notes after them stay)."""
    gone = {id(c) for c in old}
    out, placed = [], False
    for context in contexts:
        if id(context) in gone:
            if not placed:
                out += new
                placed = True
        else:
            out.append(context)
    return out if placed else list(new) + out


def _chat_trace(hits):
    """36/1 (Z1): where two answers to the same question part: the hash of the passages
    retrieved (their chunk ids, in order) and of each model call's input and output.
    Hashes only, never a text."""
    calls = [[call.get("in"), call.get("out")] for call in llm.traced() or []]
    return {"run": llm.digest([[hit.get("chunk_id") for hit in hits or []], calls]),
            "hits": llm.digest([hit.get("chunk_id") for hit in hits or []]),
            "calls": calls}


def _context_hits(contexts):
    """The retrieval hits a result reports: rank, path, chunk, page, score, snippet."""
    hits = []
    for i, c in enumerate(contexts, 1):
        snippet = llm.card_snippet(c)
        hits.append({"rank": i, "path": c.get("source_path"),
                     "chunk_id": c.get("chunk_id"),
                     "page_number": c.get("page_number"),
                     "score": c.get("score"), "snippet": snippet})
    return hits


def _previous_task(user, drive, conversation_id):
    """The latest task job of this conversation (the default thread has none)."""
    if not conversation_id:
        return None
    for job in JOBS.list(user, drive):
        request = job.get("request") or {}
        if (request.get("kind") == office_task.KIND
                and request.get("conversation_id") == conversation_id):
            return job
    return None


def _previous_items(user, drive, conversation_id, job):
    """The files of the conversation's previous round: the newer of its latest
    task (what it ran on, as the user started it) and its pending proposal."""
    pending = PROPOSALS.latest(user, drive, conversation_id)
    if pending and (job is None or pending.get("created", 0) >= job.get("created", 0)):
        return list(pending.get("items") or [])
    return list(((job or {}).get("request") or {}).get("items") or [])


def _task_sources(job):
    """Every file a task's result can carry: the files it read (the requested
    items when it read none), its sample and the ones of the tasks it followed."""
    request = job.get("request") or {}
    pack = (job.get("result") or {}).get("pack") or {}
    paths = [entry.get("path") for entry in pack.get("files") or [] if entry.get("path")]
    if not paths:
        paths = list(request.get("items") or [])
    sample = office_task.sample_path(request)
    return paths + ([sample] if sample else []) + list(request.get("context_files") or [])


def _task_visible(job, req_scope, access, protected_ok=False):
    """May a task's result reach this request? Only when every file it can
    carry is inside the request's scope and visible to the caller now: a
    result never brings a wider scope's data into a narrower one. A protected
    record's data stays out of other answers' context (E29) unless
    `protected_ok` (the task's own refinement, logged with its sources)."""
    check = _visible(access)
    paths = _task_sources(job)
    return bool(paths) and all(req_scope.contains_path(path) and check(path)
                               and (protected_ok or not _protected_path(path))
                               for path in paths)


def _conversation_task_jobs(user, drive, conversation_id, req_scope, access):
    """The caller's finished tasks of this conversation it may see, newest first."""
    if not conversation_id:
        return []
    return [job for job in JOBS.list(user, drive)
            if (job.get("request") or {}).get("kind") == office_task.KIND
            and (job.get("request") or {}).get("conversation_id") == conversation_id
            and job.get("finished") and _task_visible(job, req_scope, access)]


def _conversation_tasks(user, drive, conversation_id, req_scope, access):
    """The conversation's finished tasks as history turns (task_context)."""
    return task_context.task_turns(
        _conversation_task_jobs(user, drive, conversation_id, req_scope, access))


def _follow_up(user, drive, query, req_scope, access, conversation_id, history,
               continued=None):
    """What a task takes from the conversation it is asked in (R-M7): {context,
    root_query, context_files, follows}, {} when nothing. `history` is the
    caller's validated thread (None: no thread the caller may read, so none of
    its tasks either); `continued` the task the request refines (R-M9), else
    the conversation's latest finished task the caller may see."""
    jobs = (_conversation_task_jobs(user, drive, conversation_id, req_scope, access)
            if history is not None else [])
    turns = task_context.merge(history or [], task_context.task_turns(jobs))
    # A proposal's turn is the request itself: it is not an earlier message.
    while len(turns) >= 2 and turns[-2].get("role") == "user" and not turns[-1].get("task") \
            and (turns[-2].get("content") or "").strip() == query.strip():
        turns = turns[:-2]
    previous = continued if continued is not None else (jobs[0] if jobs else None)
    request = (previous or {}).get("request") or {}
    root = task_context.origin_of(turns, request)
    if root and root.strip() == query.strip():
        root = None
    shown = None
    if previous is not None:
        shown = {"query": request.get("query") or "",
                 "text": task_context.job_text(previous, refine=continued is not None),
                 "job_id": previous.get("job_id")}
    # The root stays with the chain; the block names it only when it is not
    # the previous request itself.
    named_root = root if root and root.strip() != (request.get("query") or "").strip() \
        else None
    context = task_context.build(turns, named_root, shown, refine=continued is not None)
    if not context:
        return {}
    files = []
    for job in ([previous] if previous is not None else []) + jobs[:task_context.MAX_TASKS]:
        files += _task_sources(job)
    return {"context": context, "root_query": root, "context_files": sorted(set(files)),
            "follows": previous.get("job_id") if previous is not None else None}


def _suggest(user, drive, query, req_scope, access, conversation_id=None, files=None,
             force=False):
    """Recognition and, for a task, the stored proposal: (decision, record),
    record None when the message is not taken for a task. `files` are the
    files the client picked for the message; `force` skips the recognition
    (the user asked for a task). Picked or named files are the proposal as
    they are; so are the previous round's files when the request points back
    at them; a named folder keeps the search inside it (R-M6, R-M10)."""
    check = _visible(access)
    named = [corpus.norm(str(f)) for f in (files or []) if f]
    if not named:
        named = named_files.resolve(MIRROR, req_scope.drive_roots, query, visible=check)
    named = [path for path in named if req_scope.contains_path(path) and check(path)]
    job = _previous_task(user, drive, conversation_id)
    previous = (job or {}).get("request")
    if force:
        decision = {"kind": office_suggest.TASK, "by": office_suggest.FORCED,
                    "cues": office_suggest.cues(query)}
    else:
        decision = office_suggest.recognize(query, named, (previous or {}).get("query"),
                                            SUGGEST_MODEL)
    if decision["kind"] != office_suggest.TASK:
        return decision, None
    max_files = min(OFFICE_TASK["max_files"], office_task.MAX_ITEMS)
    # R-K3: a chosen folder stays whole up to what the batches can read; the card
    # says how much one run reads.
    max_total = OFFICE_TASK["max_files"] * OFFICE_TASK["max_batches"]
    back = []
    if not named and (office_suggest.refers_back(query)
                      or (job is not None and office_suggest.refers_to_result(query))):
        back = [path for path in _previous_items(user, drive, conversation_id, job)
                if req_scope.contains_path(path) and check(path)]
    chosen = named or back
    files = _suggest_files(req_scope, access, chosen)
    proposal = None
    if chosen:
        proposal = office_suggest.explicit(
            query, chosen, files, max_files,
            office_suggest.FROM_NAMED if named else office_suggest.FROM_PREVIOUS, max_total)
        if not proposal["files"]:
            proposal = None
    if proposal is None:
        proposal = office_suggest.propose(
            query, req_scope.drive_roots, files,
            anchors=list((previous or {}).get("items") or []), max_files=max_files,
            within=named_files.folders(query, req_scope.drive_roots, files),
            max_total=max_total, headers=_suggest_headers(req_scope, access, files),
            identified=_suggest_identified(query, req_scope, access),
            **_suggest_passages(query, req_scope, access))
    # A keyword search's left-out matches are not part of the selection; a chosen
    # folder's files beyond what was proposed are.
    whole = proposal.get("basis") != office_suggest.FROM_SEARCH
    proposal["coverage"] = _coverage(query, proposal["files"],
                                     proposal.get("total") if whole else None)
    # The scope the proposal was made in: it starts in that, never a wider one (R-K5).
    proposal.update(query=query, recognition=decision,
                    params=office_suggest.parameters(query),
                    scope_drives=list(req_scope.drive_roots))
    return decision, PROPOSALS.put(user, drive, proposal, conversation_id)


def _proposal_days():
    return PROPOSALS.ttl / 86400.0


def _turn_proposals(user, drive, conversation_id, turns):
    """What became of the task proposals a reopened conversation's turns carry
    (E59): `proposal_state` on the turn, pending (the proposal as the card
    shows it, to start from), started (the task) or expired (gone, dismissed
    or never this conversation's). The start itself stays behind the same
    checks as ever: the proposal's scope, the caller's drive, once."""
    link = None if conversation_id in (None, "", conversations.DEFAULT_ID) else conversation_id
    started = None
    for turn in turns:
        pid = turn.get("proposal_id")
        if not pid:
            continue
        record = PROPOSALS.get(user, drive, pid)
        if record is not None and record.get("conversation_id") == link:
            turn["proposal_state"] = {"state": "pending",
                                      "proposal": office_suggest.view(record)}
            continue
        if started is None:
            started = {}
            for job in JOBS.list(user, drive):
                request = job.get("request") or {}
                if request.get("kind") == office_task.KIND and request.get("proposal_id"):
                    started[request["proposal_id"]] = job
        job = started.get(pid)
        if job is not None and (job.get("request") or {}).get("conversation_id") == link:
            turn["proposal_state"] = {"state": "started", "job_id": job.get("job_id"),
                                      "query": (job.get("request") or {}).get("query") or ""}
        else:
            turn["proposal_state"] = {"state": "expired"}
    return turns


def _proposal_turn(user, drive, query, lang, req_scope, profile, conversation_id,
                   thread_scope, agent, record):
    """The proposal as the chat's answer: the card is stored as the assistant's
    turn, the proposal itself goes with the result for the client to start."""
    session_scope = chat_policy.history_scope(req_scope.session_scope, profile)
    if conversation_id and thread_scope:
        session_scope = thread_scope
    lang = lang or llm.detect_lang(query) or None
    shown = office_suggest.card(record, lang, _proposal_days())
    stored = SESSIONS.record(user, session_scope, query, shown,
                             conversation_id=conversation_id,
                             proposal_id=record["proposal_id"])
    if stored == 1:
        _title_thread(user, session_scope, conversation_id, query, shown, lang)
    aid = confidence.audit_id(user, drive, query, shown)
    result = {"ok": True, "drive": corpus.norm(drive), "user": user,
              "corpus_id": req_scope.corpus_id,
              "answer": "%s\n\n---\n**Adatkontroll & Audit Info**\n* Profile: %s\n* Audit ID: %s"
                        % (shown, profile, aid),
              "backend": "office agent (proposal)", "action": None, "profile": profile,
              "audit_id": aid, "agent": (agent or "").strip().lower() or llm.DEFAULT_AGENT,
              "confidence": None, "citations": [], "hits": [],
              "office_proposal": office_suggest.view(record)}
    if conversation_id:
        result["conversation_id"] = conversation_id
    TRACES.put(aid, {"ts": time.time(), "user": user, "drive": corpus.norm(drive),
                     "corpus_id": req_scope.corpus_id, "scope": req_scope.as_dict(),
                     "action": None, "agent": result["agent"], "lang": lang,
                     "profile": profile, "question": query, "answer": shown,
                     "backend": result["backend"], "confidence": None,
                     "citations": [], "hits": []})
    return result


def _inventory_places(query, req_scope, access, files):
    """What an inventory question is about: the files the client picked, else the
    folders the question names, else every drive of the scope."""
    picked = [corpus.norm(str(path)) for path in files or [] if path]
    if picked:
        return picked
    named = named_files.folders(query, req_scope.drive_roots,
                                _suggest_files(req_scope, access))
    return named or list(req_scope.drive_roots)


def _inventory_turn(user, drive, query, question, lang, req_scope, access, files, profile,
                    conversation_id, thread_scope, agent):
    """The answer to an inventory question (R-K3): the metadata of every file of the
    selection (workpack.inventory over the metadata mirror, the same scope, ACL and
    exclusions as a task's pack), no file read, no model call. None when the
    selection cannot be listed: the chat answers as before."""
    places = [path for path in _inventory_places(query, req_scope, access, files)
              if not workpack.invalid(path) and req_scope.contains_path(path)]
    if not places:
        return None
    source = workpack.ChannelSource(MIRROR, WSFS, None)
    if places == list(req_scope.drive_roots):
        # An empty drive has nothing in the mirror: it holds no file, not a missing one.
        places = [root for root in places if source.kind(root) is not None] or places
    try:
        _, entries, skipped = workpack.inventory(
            source, places, req_scope, visible=_visible(access),
            result_folder=OFFICE_TASK["result_folder"])
    except workpack.WorkPackError as e:
        if e.code != "missing" or any(source.kind(path) for path in places):
            sys.stderr.write("[adapter] inventory: %s\n" % e)
            return None
        entries, skipped = [], []
    except workpack.SourceUnavailable as e:
        sys.stderr.write("[adapter] inventory: %s\n" % e)
        return None
    lang = lang or llm.detect_lang(query) or None
    shown = office_inventory.answer(question, entries, skipped, places, req_scope.drive_roots,
                                    office_suggest.lang_code(lang))
    session_scope = chat_policy.history_scope(req_scope.session_scope, profile)
    if conversation_id and thread_scope:
        session_scope = thread_scope
    stored = SESSIONS.record(user, session_scope, query, shown, conversation_id=conversation_id)
    if stored == 1:
        _title_thread(user, session_scope, conversation_id, query, shown, lang)
    aid = confidence.audit_id(user, drive, query, shown)
    counted = office_inventory.narrow(entries, question.get("types"))
    result = {"ok": True, "drive": corpus.norm(drive), "user": user,
              "corpus_id": req_scope.corpus_id,
              "answer": "%s\n\n---\n**Adatkontroll & Audit Info**\n* Profile: %s\n* Audit ID: %s"
                        % (shown, profile, aid),
              "backend": "office agent (inventory)", "action": None, "profile": profile,
              "audit_id": aid, "agent": (agent or "").strip().lower() or llm.DEFAULT_AGENT,
              "confidence": None, "citations": [], "hits": [],
              "inventory": {"files": len(counted), "skipped": len(skipped),
                            "types": list(question.get("types") or []),
                            "kind": question.get("kind"), "places": places}}
    if conversation_id:
        result["conversation_id"] = conversation_id
    TRACES.put(aid, {"ts": time.time(), "user": user, "drive": corpus.norm(drive),
                     "corpus_id": req_scope.corpus_id, "scope": req_scope.as_dict(),
                     "action": None, "agent": result["agent"], "lang": lang,
                     "profile": profile, "question": query, "answer": shown,
                     "backend": result["backend"], "confidence": None,
                     "citations": [], "hits": []})
    return result


def _coverage(query, paths, total=None):
    """What a task would read of these files (office_batch.coverage), the sizes from
    the metadata mirror; `total` a larger count the selection has beyond `paths`."""
    entries = [{"path": path, "size": (MIRROR.get(path) or {}).get("size")} for path in paths]
    found = office_batch.coverage(entries, query, OFFICE_TASK["max_files"],
                                  OFFICE_TASK["max_batches"], OFFICE_TASK["max_bytes"])
    if total and total > found["files"]:
        needed = office_batch.needed(total, found["max_files"])
        found.update(files=total, over=total > found["max_files"], batches=needed,
                     fits=needed <= found["max_batches"])
    if found.get("inventory"):
        found["over"] = False
    return found


def _suggest_summary(decision, record):
    """What the query log keeps of a recognition: never a file name."""
    return {"ok": True, "kind": decision["kind"], "by": decision["by"],
            "cues": list(decision.get("cues") or []),
            "proposal_id": (record or {}).get("proposal_id"),
            "files": len((record or {}).get("files") or []),
            "basis": (record or {}).get("basis"),
            "whole_folder": bool((record or {}).get("folders"))}


def _task_position(job, user, drive):
    """The queue position of a job: its own queue for a task."""
    if ((job or {}).get("request") or {}).get("kind") == office_task.KIND:
        return TASKS.position(job.get("job_id"), user, drive)
    return HEAVY_SCHEDULER.position((job or {}).get("job_id"), user, drive)


# -- saving a task's result: the approved one (/ui/task/save), a scheduled run's -------

class _SaveRefused(Exception):
    """A result that cannot be saved as asked: the reply's status and body."""

    def __init__(self, status, body):
        super().__init__(body.get("error"))
        self.status = status
        self.body = body


def _task_output_choice(job, output, asked):
    """(output, format) of a save: the filled sample (`template`, the sample's
    format) or the own report as DOCX, XLSX or PPTX (`report`). Without `output`,
    the filled sample when there is one and the format does not ask for another.
    _SaveRefused 400 for anything else."""
    available = office_task.outputs(job)
    fill = (job.get("result") or {}).get("template") or {}
    asked = str(asked or "").strip().lower()
    output = str(output or "").strip().lower()
    if not output:
        output = office_task.OUTPUT_TEMPLATE if (
            office_task.OUTPUT_TEMPLATE in available
            and asked in ("", fill.get("format"))) else office_task.OUTPUT_REPORT
    fmt = fill.get("format") if output == office_task.OUTPUT_TEMPLATE else (asked or "docx")
    if output not in (office_task.OUTPUT_TEMPLATE, office_task.OUTPUT_REPORT) or \
            (output == office_task.OUTPUT_REPORT and fmt not in office_task.FORMATS) or \
            (output == office_task.OUTPUT_TEMPLATE and asked not in ("", fmt)):
        raise _SaveRefused(400, {"ok": False,
                                 "error": "unsupported format: %s" % (asked or output)})
    return output, fmt


def _task_content(job, output, fmt, offset, current, access, box_user, master, notice=None):
    """The file of a task's result (bytes). `current` is the caller's scope now (a
    sample is read again in it), `master()` the slide master of a deck, `notice` a
    line under the report's title (a scheduled run saved without a person's
    approval). _SaveRefused when the sample cannot be filled."""
    result = job.get("result") or {}
    if output == office_task.OUTPUT_TEMPLATE:
        return _task_filled(job, result.get("template") or {}, current, access, box_user,
                            offset)
    report = result.get("report") or {}
    if notice:
        report = dict(report, notice=notice)
    return office_task.render(report, fmt,
                              TEMPLATES.docx_frame() if fmt in ("docx", "xlsx", "pdf") else None,
                              offset=offset, master=master() if fmt == "pptx" else None,
                              logo=_company_logo(), slogan=_company_slogan(report.get("lang")))


def _deck_pictures(content):
    """[PNG bytes] of each slide of the deck `content`, or None. The last few decks are
    kept by their digest: a user who opens the preview again does not wait twice."""
    key = hashlib.sha256(content).hexdigest()
    with _DECK_PREVIEW_LOCK:
        pages = _DECK_PREVIEWS.pop(key, None)
        if pages is not None:
            _DECK_PREVIEWS[key] = pages
            return pages
    pages = DECK_RENDER.render(content, DECK_PREVIEW_WIDTH)
    if pages is None:
        return None
    with _DECK_PREVIEW_LOCK:
        _DECK_PREVIEWS[key] = pages
        while len(_DECK_PREVIEWS) > DECK_PREVIEW_CACHE:
            _DECK_PREVIEWS.pop(next(iter(_DECK_PREVIEWS)))
    return pages


def _task_filled(job, fill, current, access, box_user, offset=None):
    """The filled sample of a task (bytes). The sample is read again with the scope
    `current` and the ACL now (a sample that can no longer be seen is not used,
    403/404) and must be the file the task ran on (409 `sample_changed`). `offset`:
    the caller's UTC offset in minutes (dates a deck's cover)."""
    request = job.get("request") or {}
    kept = [root for root in request.get("scope_drives") or [] if root in current.drive_roots]
    if not kept:
        raise _SaveRefused(403, {"ok": False, "error": "out_of_scope",
                                 "message": "the task's drives are no longer in your scope"})
    req_scope = current if set(kept) == set(current.drive_roots) else current.narrow(kept)
    conf = dict(TEMPLATE_FILL, offset=offset)
    if (fill.get("sample") or {}).get("source") == "library":
        return _library_filled(job, fill, kept, access, conf)
    path = (fill.get("sample") or {}).get("path") or office_task.sample_path(request)
    source = _task_source(dict(request, box_user=box_user), [path])
    try:
        _, raw = workpack.fetch_file(source, path, req_scope, _visible(access),
                                     max_bytes=sample_fill.MAX_BYTES)
        return sample_fill.write(fill, raw, conf)
    except workpack.WorkPackError as e:
        raise _SaveRefused(e.status, dict(e.as_dict(), ok=False))
    except sample_fill.SampleChanged as e:
        raise _SaveRefused(409, {"ok": False, "error": "sample_changed", "message": str(e)})
    except Exception as e:  # noqa: BLE001 -- the filler's or the guard's refusal
        sys.stderr.write("[adapter] office task %s: the sample cannot be filled: %s\n"
                         % (job["job_id"], e))
        raise _SaveRefused(409, {"ok": False, "error": "template_unavailable",
                                 "reason": getattr(e, "reason", None) or getattr(e, "code", None)})


def _library_filled(job, fill, scope_drives, access, conf):
    """The filled library template of a task (bytes): the template is read again with
    the rooms now (gone: 404, not visible any more: 403) and must be the stored file
    the task ran on (409 `sample_changed`)."""
    try:
        raw, _, _ = library_template(fill["sample"]["id"], scope_drives, access)
        return sample_fill.write(fill, raw, conf)
    except template_library.LibraryError as e:
        refusal = _library_refusal(e)
        if refusal is not None:
            raise _SaveRefused(refusal.status, dict(refusal.as_dict(), ok=False))
        raise _SaveRefused(409, {"ok": False, "error": "template_unavailable",
                                 "reason": e.code})
    except sample_fill.SampleChanged as e:
        raise _SaveRefused(409, {"ok": False, "error": "sample_changed", "message": str(e)})
    except Exception as e:  # noqa: BLE001 -- the filler's or the guard's refusal
        sys.stderr.write("[adapter] office task %s: the template cannot be filled: %s\n"
                         % (job["job_id"], e))
        raise _SaveRefused(409, {"ok": False, "error": "template_unavailable",
                                 "reason": getattr(e, "reason", None) or getattr(e, "code", None)})


def _deliver_file(user, drive, name, content, fmt, box_user, promoted, target=None):
    """Store a generated file in the session store of (user, drive), then transfer it
    to the ViVeSecBox drive `target` (the drive itself by default) in the name of
    `box_user`; the stored copy's download link when the transfer did not happen.
    `promoted`: the box named no drive and the user picked none (the copy stays)."""
    target = target or drive
    stored = FILES.save(user, drive, name, content)
    download = "%s?%s" % (FILES_DOWNLOAD_PATH, urllib.parse.urlencode({"name": stored}))
    kept = {"ok": True, "transferred": False, "stored": True, "name": stored, "format": fmt,
            "size": len(content), "download": download}
    if promoted:
        return dict(kept, reason="no-drive")
    if box_user is None or corpus.is_local(corpus.norm(target)):
        # A local room or an unlinked local account: no ViVeSecBox drive to
        # deliver to, the stored copy is offered for download.
        return dict(kept, reason="no-channel")
    try:
        reply = _put_to_drive(box_user, target, stored, content)
    except wsfs.ChannelError:
        return dict(kept, reason="no-channel")
    if reply.get("path"):
        # Delivered to the drive: the session copy is no longer needed.
        FILES.delete(user, drive, stored)
        return dict({"ok": True, "transferred": True, "name": stored,
                     "format": fmt, "size": len(content), "path": reply["path"]},
                    **_saved_drive(target))
    return dict(kept, reason=reply.get("error") or "unknown")


def _saved_drive(target):
    """The drive a result went to, as the save reply names it: its root and its
    display name (the same name /ui/scope lists). The server decides it, the UI
    only shows it: a result goes to the room the app was opened from, which need
    not be the drive the question ran on."""
    root = corpus.norm(target).rstrip("/")
    return {"drive": root, "drive_name": root.rsplit("/", 1)[-1]}


def _put_to_drive(box_user, target, name, content):
    """put-file of `name` to the ViVeSecBox drive `target` in the name of `box_user`:
    the box's reply; wsfs.ChannelError without a channel."""
    return WSFS.put_file(box_user, corpus.norm(target), name, content,
                         retries=PUTFILE_RETRIES, retry_delay=PUTFILE_RETRY_DELAY,
                         timeout=PUTFILE_TIMEOUT) or {}


def _store_save(user, drive, target, name, content, fmt, writer, req_scope, access, folder=None):
    """A result into the local room `target`, `<room>/<result folder>/` (or `<room>/<folder>/`,
    a schedule's folder, schedule_output.clean_folder), as an upload
    of the user's (scanned, then indexed). On a standalone box the result folder
    is the user's own, `<room>/<result folder>/<owner key>/` (AH6). The copy is
    stored first under (user, drive); it stays for download when the room cannot
    take the file."""
    stored = FILES.save(user, drive, name, content)
    kept = {"ok": True, "transferred": False, "stored": True, "name": stored,
            "format": fmt, "size": len(content),
            "download": "%s?%s" % (FILES_DOWNLOAD_PATH,
                                   urllib.parse.urlencode({"name": stored}))}
    if not writer:
        return dict(kept, reason="not_allowed")
    if STORE.extensions is not None and \
            drivestore.extension_of(stored) not in STORE.extensions:
        return dict(kept, reason="type_not_allowed")
    visible = _visible(access)
    if not folder and _own_outputs_private():
        # AH6: a user's outputs go into their own folder, which only they and the
        # administrators read (own_outputs.private_rule). AI13: named after the user.
        folder = own_outputs.user_folder_named(OFFICE_TASK["result_folder"],
                                               PEOPLE.folder_for(user)) \
            or own_outputs.user_folder(OFFICE_TASK["result_folder"], user)
        if folder is None:
            return dict(kept, reason="invalid_path")
    try:
        folder = STORE.canonical("%s/%s" % (STORE.room_root(corpus.norm(target)),
                                            folder or OFFICE_TASK["result_folder"]))
        if not req_scope.contains_path(folder):
            return dict(kept, reason="out_of_scope")
        path = None
        for attempt in range(1, 101):
            candidate = STORE.canonical("%s/%s" % (folder, office_task.numbered(stored,
                                                                                attempt)))
            problem = STORE.conflict(candidate)
            if problem == "parent_is_file":
                return dict(kept, reason="parent_is_file")
            if problem is None and STORE.kind(candidate) is None \
                    and not STORE.pending_for(candidate):
                path = candidate
                break
        if path is None:
            return dict(kept, reason="exists")
        if not visible(path):
            return dict(kept, reason="not_allowed")
        record = STORE.receive(io.BytesIO(content).read, len(content), user,
                               corpus.norm(target), path)
    except drivestore.StoreError as e:
        return dict(kept, reason=e.code)
    UPLOADS.submit(record["id"])
    FILES.delete(user, drive, stored)
    return dict({"ok": True, "transferred": True, "name": path.rsplit("/", 1)[-1],
                 "format": fmt, "size": len(content), "path": path,
                 "upload": _upload_view(record)}, **_saved_drive(target))


def _save_entry(user, out, fmt, output, digest, **extra):
    """A save as the task keeps it (`task_saves`)."""
    return dict({"at": time.time(), "by": user, "format": fmt, "output": output,
                 "sha256": digest, "name": out.get("name"), "path": out.get("path"),
                 "transferred": bool(out.get("transferred")), "reason": out.get("reason"),
                 "drive": out.get("drive"), "drive_name": out.get("drive_name")},
                **extra)


def _save_event(user, drive, job, out, entry):
    STORE.event("agent_result", user, out.get("path") or corpus.norm(drive),
                job=job["job_id"], format=entry["format"], output=entry["output"],
                sha256=entry["sha256"], transferred=entry["transferred"],
                reason=out.get("reason"), upload=(out.get("upload") or {}).get("id"))
    sys.stderr.write("[adapter] office task %s saved by %s: %s %s\n" % (
        job["job_id"], user, entry["format"], out.get("path") or out.get("reason")))


def _maintenance_loop():
    """Periodic housekeeping for conversations and retained query jobs."""
    while True:
        time.sleep(30)
        try:
            SESSIONS.sweep()
        except Exception as e:  # noqa: BLE001
            sys.stderr.write("[adapter] session sweep failed: %s\n" % e)
        try:
            SESSIONS.retire()
        except Exception as e:  # noqa: BLE001
            sys.stderr.write("[adapter] conversation retention failed: %s\n" % e)
        try:
            JOBS.sweep()
        except Exception as e:  # noqa: BLE001
            sys.stderr.write("[adapter] job sweep failed: %s\n" % e)


def _rag_headers(extra=None):
    h = {}
    if RAG_API_KEY:
        h["X-API-Key"] = RAG_API_KEY
    if extra:
        h.update(extra)
    return h


def rag_post_json(path, obj, timeout=600):
    data = json.dumps(obj).encode("utf-8")
    req = urllib.request.Request(RAG_URL + path, data=data, method="POST",
                                 headers=_rag_headers({"Content-Type": "application/json"}))
    return _rag_call(req, timeout)


def rag_post_raw(path, raw):
    req = urllib.request.Request(RAG_URL + path, data=raw, method="POST",
                                 headers=_rag_headers({"Content-Type": "application/octet-stream"}))
    return _rag_call(req)


def rag_get(path, timeout=600):
    req = urllib.request.Request(RAG_URL + path, method="GET", headers=_rag_headers())
    return _rag_call(req, timeout)


def _rag_call(req, timeout=600):
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode("utf-8"))
        except Exception:  # noqa: BLE001
            body = {"ok": False, "error": "rag http %s" % e.code}
        raise RagError(e.code, body)


# AL1: the ViVeSecBox frame socket rejects an HTTP error answer without its body, so the
# page could only say that the box refused, not why. A page that asks for it (this
# media type parameter in Accept, which the frame socket carries) gets a JSON error
# answer as a 200 with its status under ERRORS_STATUS_KEY, and turns it back into the
# error it was (src/lib/rag/frame-rejection.ts). Other callers keep the real status.
ERRORS_IN_BODY = "vivesec-errors=body"
ERRORS_STATUS_KEY = "vivesec_http_status"


def _errors_in_body(headers):
    return ERRORS_IN_BODY in (headers.get("Accept") or "").replace(" ", "").lower()


# The real ViVeSecBox frame socket does not pass the Accept parameter on (a 400 of a
# learnt source's save lost its reason through it), so the page also asks in the JSON
# body: its first member is ERRORS_FIELD, taken off here before the body is read.
ERRORS_FIELD = b'"vivesec_errors":"body"'


def unmark_errors(raw):
    """(asked, the body as the page meant it): the ERRORS_FIELD the page put first
    in a JSON object body is taken off byte for byte."""
    if raw[:1] == b"{" and raw[1:1 + len(ERRORS_FIELD)] == ERRORS_FIELD:
        rest = raw[1 + len(ERRORS_FIELD):]
        if rest[:1] == b",":
            return True, b"{" + rest[1:]
        if rest[:1] == b"}":
            return True, b"{" + rest
    return False, raw


class Handler(BaseHTTPRequestHandler):
    server_version = "ViVeSecAIBox/1.0"

    # -- io helpers ----------------------------------------------------------
    def _send(self, code, obj):
        issued = getattr(self, "_case_issued", None)
        if issued and isinstance(obj, dict) and "case_ref_issued" not in obj:
            # The number a new case was given (casenum.py) goes back with any
            # reply, a refusal after it included: the next request then names it.
            obj = dict(obj, case_ref_issued=issued)
        if code >= 400 and isinstance(obj, dict) and (
                getattr(self, "_errors_asked", False) or _errors_in_body(self.headers)):
            # AL1: the tile's frame socket drops an error answer's body; the page asked
            # for the error as a 200 with its status (ERRORS_IN_BODY)
            obj, code = dict(obj, **{ERRORS_STATUS_KEY: code}), 200
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_text(self, code, text):
        body = (text or "").encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, code, content_type, data, extra_headers=None):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        for key, value in (extra_headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(data)

    def _read_body(self):
        """Read a request body sent either with Content-Length or chunked.

        The ViVeSecBox (aiohttp) streams file uploads with
        `Transfer-Encoding: chunked`, so a Content-Length-only reader silently
        yields an empty body and the upload fails downstream.
        """
        if "chunked" in (self.headers.get("Transfer-Encoding", "") or "").lower():
            parts = []
            total = 0
            while True:
                line = self.rfile.readline(_CHUNK_LINE_MAX)
                if not line:
                    break
                size_field = line.split(b";", 1)[0].strip()
                try:
                    n = int(size_field, 16)
                except ValueError:
                    break
                if n == 0:
                    while True:  # trailer section, ends on the blank line
                        trailer = self.rfile.readline(_CHUNK_LINE_MAX)
                        if trailer in (b"\r\n", b"\n", b""):
                            break
                    break
                total += n
                if total > MAX_BODY_BYTES:
                    raise BodyTooLarge()
                parts.append(self.rfile.read(n))
                self.rfile.read(2)  # trailing CRLF of the chunk
            return self._unmark(b"".join(parts))
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length > MAX_BODY_BYTES:
            raise BodyTooLarge()
        return self._unmark(self.rfile.read(length) if length else b"")

    def _unmark(self, raw):
        asked, raw = unmark_errors(raw)
        if asked:
            self._errors_asked = True
        return raw

    def _read_json(self):
        raw = self._read_body()
        return json.loads(raw.decode("utf-8")) if raw else {}

    def _read_raw(self):
        return self._read_body()

    def _fail_rag(self, err):
        # Surface the RAG status/body verbatim so contract error codes
        # (400/401/409/503) propagate to the ViVeSecBox unchanged.
        self._send(err.status, err.body)

    def _locked_guard(self):
        # Block index writes / queries while the storage is locked (either not
        # yet unlocked, or locked by the presence watchdog). 'off' mode never
        # trips this. Returns True (and sends 503) if the request must stop.
        if STORAGE.is_locked() or _PRESENCE_LOST[0]:
            self._send(503, {"ok": False, "error": "storage locked"})
            return True
        return False

    def log_message(self, fmt, *args):
        # The peer address distinguishes the local UI from the ViVeSecBox, which
        # is the only way to tell a failed pairing from a quiet one.
        sys.stderr.write("[adapter] %s %s\n" % (self.client_address[0], fmt % args))

    def parse_request(self):
        self._began = time.monotonic()
        self._errors_asked = False
        return super().parse_request()

    def log_request(self, code="-", size="-"):
        # A slow answer is marked (AK26): the ViVeSecBox frame socket may give up
        # on it, and the page then only sees that the call got no answer.
        began = getattr(self, "_began", None)
        elapsed = time.monotonic() - began if began is not None else 0.0
        code = getattr(code, "value", code)
        path = getattr(self, "path", "").partition("?")[0]
        long_poll = path.rstrip("/").endswith("/poll")
        requestline = ("%s /api/v1/ui/video/ %s" % (self.command, self.request_version)
                       if video_routes.is_path(path) else self.requestline)
        if elapsed >= SLOW_REQUEST_S and not long_poll:
            self.log_message('"%s" %s %s slow=%.1fs', requestline, code, size, elapsed)
        else:
            self.log_message('"%s" %s %s', requestline, code, size)

    # -- channel and identity (E02) --------------------------------------------
    def _peer_is_loopback(self):
        host = (self.client_address or ("",))[0] or ""
        try:
            address = ipaddress.ip_address(host.split("%", 1)[0])
        except ValueError:
            return False
        mapped = getattr(address, "ipv4_mapped", None)
        return (mapped or address).is_loopback

    def _is_mutual_tls(self):
        return isinstance(self.connection, ssl.SSLSocket)

    def _trusted_channel(self):
        """The mTLS listener (client certificate already verified by the TLS
        layer) or a process on the box calling directly -- never a request a
        local reverse proxy relayed from the network."""
        return self._is_mutual_tls() or (self._peer_is_loopback() and not self._forwarded())

    def _forwarded(self):
        """A loopback request relayed by a local reverse proxy (the box-hosted
        UI marks every relayed call) really comes from somebody else."""
        return any(self.headers.get(name) for name in _FORWARDED_HEADERS)

    def _http_scope_guard(self, method, path):
        """Refuse a non-pairing endpoint to a network peer on plain HTTP when
        ADAPTER_HTTP_SCOPE=pairing. Returns True when the request must stop.

        With two channels the ViVeSecBox surfaces (index sync, ws-fs) need
        mutual TLS even from loopback, and the box's own web front may reach the
        UI endpoints over loopback: there a token is required (_verifier)."""
        if TWO_CHANNEL and not self._is_mutual_tls():
            if integration.is_vivesecbox_path(path) and not path.startswith("/api/v1/init/"):
                self._send(403, {"ok": False, "error": "endpoint available over mutual TLS only"})
                return True
            if self._peer_is_loopback() and path.startswith("/api/v1/ui/"):
                return False
        if HTTP_SCOPE != HTTP_SCOPE_PAIRING or self._trusted_channel():
            return False
        if (method, path) in PAIRING_ROUTES:
            return False
        self._send(403, {"ok": False, "error": "endpoint available over mutual TLS only"})
        return True

    def _integration_guard(self, path):
        """Refuse a ViVeSecBox-only endpoint (pairing, index sync, ws-fs) in
        standalone mode. Returns True when the request must stop."""
        if integration.vivesecbox_surfaces(INTEGRATION) or not integration.is_vivesecbox_path(path):
            return False
        self._send(404, {"ok": False, "error": "not available in standalone mode"})
        return True

    def _verifier(self):
        """The web channel's verifier for everything but the mTLS listener."""
        if WEB_IDENTITY is not None and not self._is_mutual_tls():
            return WEB_IDENTITY
        return IDENTITY

    def _refuse_identity(self, reason, status=403):
        sys.stderr.write("[adapter] identity rejected from %s: %s\n"
                         % (self.client_address[0], reason))
        self._send(status, {"ok": False, "error": "identity not accepted"})

    def _authenticate(self, drive=None):
        """The caller of this request, or None after the refusal was sent.

        The client gets a generic message; the reason goes to the log so a
        probe cannot tell a bad signature from an expired token.
        """
        try:
            caller = self._verifier().resolve(self.headers, drive)
        except identity.IdentityError as e:
            self._refuse_identity(e.reason, e.status)
            return None
        if TWO_CHANNEL and self._is_mutual_tls():
            # The ViVeSecBox speaks for its own users only: the local namespace
            # and the box's own rooms are not its to name.
            caller.vvs_user = None
            # The owner mark (VVS-Permissions: write,owner) only asks the auth
            # service to make the owner the app's administrator
            # (AUTH_TUNNEL_OWNER_ADMIN); it grants nothing here.
            caller.vvs_owner = "owner" in {
                part.strip().lower()
                for part in (self.headers.get("VVS-Permissions") or "").split(",")}
            if caller.user.casefold().startswith(identity.LOCAL_USER_PREFIX):
                self._refuse_identity("a ViVeSecBox user in the local namespace")
                return None
            if drive is not None and corpus.is_local(corpus.norm(drive)):
                self._refuse_identity("a ViVeSecBox request with a local room as its drive")
                return None
        elif TWO_CHANNEL:
            caller = caller.as_local()
            if drive is not None and corpus.norm(drive) not in _web_drives(caller):
                self._refuse_identity("drive not granted to the local user")
                return None
        elif not integration.drive_granted(INTEGRATION, drive, caller.drives):
            self._refuse_identity("drive not granted by the token")
            return None
        state = _user_locked(*caller.keys())
        if state == "unavailable":
            sys.stderr.write("[adapter] lifecycle state unavailable -> refusing users\n")
            self._send(503, {"ok": False, "error": "user lifecycle state unavailable"})
            return None
        if state:
            self._send(403, {"ok": False, "error": "user access locked"})
            return None
        self._caller = caller
        PEOPLE.remember(caller.user, getattr(caller, "name", ""))
        return caller

    def _access(self):
        """The caller's access context, resolved once per request."""
        if getattr(self, "_access_ctx", None) is None:
            self._access_ctx = _access_of(getattr(self, "_caller", None))
        return self._access_ctx

    def _app_access(self):
        """The caller's application principals (administrator, store writer)."""
        caller = getattr(self, "_caller", None)
        if caller is not None and (caller.local or _vvs_account(caller) is not None):
            return _app_access(caller)
        return self._access()

    def _box_user(self):
        """The ViVeSecBox user ws-fs calls are made as: the caller itself, or
        the user a local account is linked to (None when it is not linked)."""
        caller = getattr(self, "_caller", None)
        if caller is None:
            return None
        return caller.vvs_user if caller.local else (caller.user or None)

    def _local_rights(self):
        """Whether the caller acts with the rights of a local account: a caller
        of the web channel, or a ViVeSecBox user with its local account
        (_vvs_account)."""
        caller = getattr(self, "_caller", None)
        return caller is not None and (caller.local or _vvs_account(caller) is not None)

    def _store_writer(self):
        """Whether the caller may change the store. On a paired box only with
        the rights of a local account (_local_rights) whose roles allow it."""
        if INTEGRATION != integration.MODE_STANDALONE and not self._local_rights():
            return False
        return drivestore.may_write(STORE_WRITERS, self._app_access())

    def _authenticate_optional_drive(self):
        """Identity check for endpoints that touch no drive data (voice)."""
        drive = None
        raw_drive = self.headers.get("VVS-Drive")
        if raw_drive:
            try:
                drive = corpus.decode_vvs_drive(raw_drive)
            except ValueError:
                drive = None
        return self._authenticate(drive)

    # -- GET -----------------------------------------------------------------
    def do_GET(self):
        path, _, query = self.path.partition("?")
        path = path.rstrip("/")
        self._caller = None
        self._access_ctx = None
        self._case_issued = None
        if self._http_scope_guard("GET", path):
            return
        if self._integration_guard(path):
            return
        if path == "/api/v1/status":
            self._send(200, status_payload(self._trusted_channel()))
            return
        if path == "/api/v1/version":
            self._send(200, version_payload())
            return
        if path == "/api/v1/init/prepare":
            self._init_prepare()
            return
        if path == "/api/v1/ui-version":
            self._ui_version()
            return
        if path == UI_STATUS_PATH:
            self._ui_status()
            return
        if (path + "/").startswith(ui_app.PREFIX):
            self._ui_app(path)
            return
        if (path + "/").startswith(matrix_relay.PREFIX):
            self._matrix_relay()
            return
        if path == "/api/v1/ui/init":
            self._ui_init()
            return
        if path == UI_END_PATH:
            # The ViVeSecBox reports a closed tile session; nothing is held per
            # session, so it is only acknowledged.
            self._send(200, {"ok": True})
            return
        if path == "/api/v1/ws/fs":
            self._ws_fs()
            return
        if path == "/api/v1/ui/files":
            self._files_list()
            return
        if path == "/api/v1/ui/scope":
            self._scope_info()
            return
        if path == "/api/v1/ui/rooms":
            self._web_rooms()
            return
        if path == "/api/v1/ui/jobs":
            self._jobs_list(query)
            return
        if path == "/api/v1/ui/insight":
            self._ui_insight()
            return
        if path == FILES_DOWNLOAD_PATH:
            self._files_download(query)
            return
        if path == DRIVE_FILE_PATH:
            self._drive_file(self._drive_file_path_from_query(query),
                             self._drive_file_encoding_from_query(query))
            return
        if video_routes.dispatch(self, "GET", path, VIDEOS, STORE, _store_holds,
                                 HEAVY_SCHEDULER, _log_query):
            return
        if path in ("/api/v1/ui/store/info", "/api/v1/ui/store/uploads"):
            try:
                if path.endswith("/info"):
                    self._store_info()
                else:
                    self._store_uploads()
            except drivestore.StoreError as e:
                self._store_refusal(e)
            return
        admin_route = {"/api/v1/ui/admin/system": self._admin_system,
                       "/api/v1/ui/admin/rooms": self._admin_rooms,
                       "/api/v1/ui/admin/acl": self._admin_acl_get,
                       "/api/v1/ui/admin/events": self._admin_events,
                       "/api/v1/ui/admin/workcalendar": self._admin_workcalendar,
                       "/api/v1/ui/admin/schedules": self._admin_schedules,
                       "/api/v1/ui/admin/templates": self._admin_templates,
                       "/api/v1/ui/admin/company": self._admin_company,
                       "/api/v1/ui/admin/company/history": self._admin_company_history,
                       "/api/v1/ui/admin/case-numbers": self._admin_case_numbers,
                       "/api/v1/ui/admin/vat-rates": self._admin_vat_rates,
                       "/api/v1/ui/admin/update": self._admin_update,
                       "/api/v1/ui/admin/clamav": self._admin_clamav,
                       "/api/v1/ui/admin/power": self._admin_power,
                       "/api/v1/ui/admin/timezone": self._admin_timezone,
                       "/api/v1/ui/admin/company/documents": self._admin_company_documents}.get(path)
        if admin_route is not None:
            try:
                admin_route(query)
            except drivestore.StoreError as e:
                self._store_refusal(e)
            return
        if self.path in ("/", ""):
            self._send(200, {"ok": True, "service": "ViVeSec AIBox adapter"})
            return
        self._send(404, {"ok": False, "error": "Not found: %s" % self.path})

    # -- POST ----------------------------------------------------------------
    def do_POST(self):
        # A query string on a POST is legitimate, so it must not take part in
        # route matching -- otherwise POST /ui/file?path=... would 404.
        path, _, self._post_query = self.path.partition("?")
        self._caller = None
        self._access_ctx = None
        self._case_issued = None
        if self._http_scope_guard("POST", path.rstrip("/")):
            return
        if self._integration_guard(path):
            return
        try:
            if path.startswith(CONTENT_PREFIX):
                return self._content(path[len(CONTENT_PREFIX):])
            if (path.rstrip("/") + "/").startswith(matrix_relay.PREFIX):
                return self._matrix_relay()
            if video_routes.dispatch(self, "POST", path.rstrip("/"), VIDEOS, STORE,
                                     _store_holds, HEAVY_SCHEDULER, _log_query):
                return
            if path.startswith(AUTH_ADMIN_PREFIX):
                return self._auth_admin(path[len(AUTH_ADMIN_PREFIX):])
            route = {
                "/api/v1/status": self._status,
                UI_STATUS_PATH: self._ui_status,
                "/api/v1/version": self._version,
                "/api/v1/init/commit": self._init_commit,
                "/api/v1/index/get": self._get_doc,
                "/api/v1/index/get/children": self._get_children,
                "/api/v1/index/upsert/directory": self._upsert_dir,
                "/api/v1/index/upsert/file/check": self._check,
                "/api/v1/index/upsert/acl": self._upsert_acl,
                "/api/v1/index/drop/tree": self._drop_tree,
                "/api/v1/ui/query": self._query,
                "/api/v1/ui/ask": self._ask,
                "/api/v1/ui/poll": self._poll,
                "/api/v1/ui/jobs/get": self._jobs_get,
                "/api/v1/ui/jobs/seen": self._jobs_seen,
                "/api/v1/ui/jobs/cancel": self._jobs_cancel,
                "/api/v1/ui/jobs/delete": self._jobs_delete,
                "/api/v1/ui/conversations/list": self._conversations_list,
                "/api/v1/ui/conversations/create": self._conversations_create,
                "/api/v1/ui/conversations/get": self._conversations_get,
                "/api/v1/ui/conversations/rename": self._conversations_rename,
                "/api/v1/ui/conversations/delete": self._conversations_delete,
                "/api/v1/ui/save": self._save,
                "/api/v1/ui/scope/active": self._scope_active,
                "/api/v1/ui/task/get": self._task_get,
                "/api/v1/ui/task/answer": self._task_answer,
                "/api/v1/ui/task/refine": self._task_refine,
                "/api/v1/ui/task/approve": self._task_approve,
                "/api/v1/ui/task/save": self._task_save,
                "/api/v1/ui/task/preview": self._task_preview,
                "/api/v1/ui/task/suggest": self._task_suggest,
                "/api/v1/ui/task/proposal": self._task_proposal,
                "/api/v1/ui/task/dismiss": self._task_dismiss,
                "/api/v1/ui/task/start": self._task_start,
                "/api/v1/ui/task/schedule/create": self._schedule_create,
                "/api/v1/ui/task/schedule/list": self._schedule_list,
                "/api/v1/ui/task/schedule/update": self._schedule_update,
                "/api/v1/ui/task/schedule/run": self._schedule_run,
                "/api/v1/ui/task/schedule/preview": self._schedule_preview,
                "/api/v1/ui/task/schedule/delete": self._schedule_delete,
                "/api/v1/ui/file": self._drive_file_post,
                "/api/v1/ui/file/preview": self._drive_file_preview,
                "/api/v1/ui/files/children": self._ui_children,
                "/api/v1/ui/feedback": self._feedback,
                "/api/v1/ui/client-log": self._client_log,
                "/api/v1/ui/starters": self._ui_starters,
                "/api/v1/ui/stt": self._stt,
                "/api/v1/ui/tts": self._tts,
                "/api/v1/storage/unlock": self._unlock,
                "/api/v1/identity/lifecycle": self._identity_lifecycle,
                "/api/v1/admin/acl/effective": self._admin_acl_effective,
                "/api/v1/ui/graph/query": self._graph_query,
                "/api/v1/ui/graph/status": self._graph_status,
                "/api/v1/ui/graph/review/list": self._graph_review_list,
                "/api/v1/ui/graph/review/decide": self._graph_review_decide,
                "/api/v1/ui/graph/review/history": self._graph_review_history,
                "/api/v1/ui/graph/review/undo": self._graph_review_undo,
                "/api/v1/ui/graph/profile/get": self._graph_profile_get,
                "/api/v1/ui/graph/profile/set": self._graph_profile_set,
                "/api/v1/ui/graph/profile/template": self._graph_profile_template,
                "/api/v1/ui/graph/profile/suggest": self._graph_profile_suggest,
                "/api/v1/ui/graph/profile/suggest/apply": self._graph_profile_suggest_apply,
                "/api/v1/ui/graph/dossier": self._graph_dossier,
                "/api/v1/ui/graph/image/log": self._graph_image_log,
                "/api/v1/ui/graph/investigation/export": self._graph_investigation_export,
                "/api/v1/ui/graph/investigation/graph": self._graph_investigation_graph,
                "/api/v1/ui/graph/investigation/summaries":
                    self._graph_investigation_summaries,
                "/api/v1/ui/graph/reprocess/status": self._graph_reprocess_status,
                "/api/v1/ui/graph/reprocess/start": self._graph_reprocess_start,
                "/api/v1/ui/graph/reprocess/cancel": self._graph_reprocess_cancel,
                "/api/v1/ui/graph/import": self._graph_import,
                "/api/v1/ui/graph/import/sources": self._graph_import_sources,
                "/api/v1/ui/graph/import/inspect": self._graph_import_inspect,
                "/api/v1/ui/graph/import/learn": self._graph_import_learn,
                "/api/v1/ui/graph/import/learn/apply": self._graph_import_learn_apply,
                "/api/v1/ui/graph/import/aliases/apply": self._graph_import_aliases_apply,
                "/api/v1/ui/graph/import/status": self._graph_import_status,
                "/api/v1/ui/graph/import/rag": self._graph_import_rag,
                "/api/v1/ui/graph/watch/list": self._graph_watch_list,
                "/api/v1/ui/graph/watch/add": self._graph_watch_add,
                "/api/v1/ui/graph/watch/remove": self._graph_watch_remove,
                "/api/v1/ui/graph/watch/check": self._graph_watch_check,
                "/api/v1/ui/graph/watch/seen": self._graph_watch_seen,
                "/api/v1/ui/index/skipped": self._index_skipped,
                "/api/v1/ui/index/reread": self._index_reread,
                "/api/v1/ui/store/list": self._store_list,
                "/api/v1/ui/store/upload": self._store_upload,
                "/api/v1/ui/store/mkdir": self._store_mkdir,
                "/api/v1/ui/store/delete": self._store_delete,
                "/api/v1/ui/store/uploads/dismiss": self._store_dismiss,
                "/api/v1/ui/admin/rooms/create": self._admin_room_create,
                "/api/v1/ui/admin/rooms/delete": self._admin_room_delete,
                "/api/v1/ui/admin/acl": self._admin_acl_save,
                "/api/v1/ui/admin/events": self._admin_events_post,
                # POST read too: the tile drops a GET's query string
                "/api/v1/ui/admin/workcalendar": self._admin_workcalendar,
                "/api/v1/ui/admin/workcalendar/save": self._admin_workcalendar_save,
                "/api/v1/ui/admin/schedules": self._admin_schedules,
                "/api/v1/ui/admin/schedules/pause": self._admin_schedule_pause,
                "/api/v1/ui/admin/schedules/resume": self._admin_schedule_resume,
                "/api/v1/ui/admin/templates/docx": self._admin_template_docx,
                "/api/v1/ui/admin/templates/docx/activate": self._admin_template_activate,
                "/api/v1/ui/admin/templates/docx/preview": self._admin_template_preview,
                "/api/v1/ui/admin/templates/xlsx/read": self._admin_template_xlsx_read,
                "/api/v1/ui/admin/templates/xlsx": self._admin_template_xlsx,
                "/api/v1/ui/admin/templates/library/list": self._admin_library_list,
                "/api/v1/ui/admin/templates/library/upload": self._admin_library_upload,
                "/api/v1/ui/admin/templates/library/rename": self._admin_library_rename,
                "/api/v1/ui/admin/templates/library/assign": self._admin_library_assign,
                "/api/v1/ui/admin/templates/library/delete": self._admin_library_delete,
                "/api/v1/ui/admin/templates/library/default": self._admin_library_default,
                "/api/v1/ui/templates/library/list": self._library_list,
                "/api/v1/ui/admin/company/fact": self._admin_company_fact,
                "/api/v1/ui/admin/company/state": self._admin_company_state,
                "/api/v1/ui/admin/company/delete": self._admin_company_delete,
                "/api/v1/ui/admin/company/restore": self._admin_company_restore,
                "/api/v1/ui/admin/company/settings": self._admin_company_settings,
                "/api/v1/ui/admin/company/extract": self._admin_company_extract,
                "/api/v1/ui/admin/company/extract/cancel": self._admin_company_extract_cancel,
                # The tile and the Matrix bootloader drop a GET's query string.
                "/api/v1/ui/admin/company/history": self._admin_company_history,
                "/api/v1/ui/admin/company/documents": self._admin_company_documents,
                "/api/v1/ui/admin/company/logo": self._admin_company_logo,
                "/api/v1/ui/admin/company/logo/delete": self._admin_company_logo_delete,
                "/api/v1/ui/company/view": self._company_read,
                "/api/v1/ui/company/logo": self._company_logo_read,
                "/api/v1/ui/scope/search": self._scope_search,
                "/api/v1/ui/admin/update/install": self._admin_update_install,
                "/api/v1/ui/admin/update/rollback": self._admin_update_rollback,
                "/api/v1/ui/admin/update/check": self._admin_update_check,
                "/api/v1/ui/admin/update/license": self._admin_update_license,
                "/api/v1/ui/admin/clamav": self._admin_clamav,
                "/api/v1/ui/admin/clamav/upload": self._admin_clamav_upload,
                "/api/v1/ui/admin/clamav/discard": self._admin_clamav_discard,
                "/api/v1/ui/admin/clamav/download": self._admin_clamav_download,
                "/api/v1/ui/admin/clamav/install": self._admin_clamav_install,
                "/api/v1/ui/admin/power/request": self._admin_power_request,
                "/api/v1/ui/admin/timezone": self._admin_timezone,
                "/api/v1/ui/admin/timezone/set": self._admin_timezone_set,
                "/api/v1/ui/admin/questions/list": self._admin_questions_list,
                "/api/v1/ui/admin/questions/hide": self._admin_questions_hide,
                "/api/v1/ui/admin/questions/regenerate": self._admin_questions_regenerate,
                "/api/v1/ui/admin/reindex/list": self._admin_reindex_list,
                "/api/v1/ui/admin/reindex/start": self._admin_reindex_start,
                "/api/v1/ui/querylog": self._ui_querylog,
                "/api/v1/ui/jobs/list": self._jobs_list,
                "/api/v1/ui/case-numbers/next": self._case_numbers_next,
                "/api/v1/ui/case-numbers/list": self._case_numbers_list,
                "/api/v1/ui/case-numbers/validate": self._case_numbers_validate,
                "/api/v1/ui/admin/case-numbers": self._admin_case_numbers,
                "/api/v1/ui/admin/case-numbers/save": self._admin_case_numbers_save,
                "/api/v1/ui/admin/case-numbers/preview": self._admin_case_numbers_preview,
                "/api/v1/ui/admin/vat-rates": self._admin_vat_rates,
                "/api/v1/ui/admin/vat-rates/save": self._admin_vat_rates_save,
                "/api/v1/ui/link/preview": self._link_preview,
                "/api/v1/ui/link/confirm": self._link_confirm,
                "/api/v1/ui/link/status": self._link_status,
                "/api/v1/ui/profile/get": self._user_profile_get,
                "/api/v1/ui/profile/save": self._user_profile_save,
                "/api/v1/ui/profile/snooze": self._user_profile_snooze,
            }.get(path.rstrip("/"))
            if route is None:
                self._send(404, {"ok": False, "error": "Not found: %s" % path})
                return
            route()
        except drivestore.StoreError as e:
            self._store_refusal(e)
        except RagError as e:
            self._fail_rag(e)
        except BodyTooLarge:
            self._send(413, {"ok": False, "error": "request body too large"})
        except ValueError as e:
            self._send(400, {"ok": False, "error": str(e)})
        except Exception as e:  # noqa: BLE001
            self._send(500, {"ok": False, "error": str(e)})

    # -- diff-sync reads (served from the mirror) ----------------------------
    def _status(self):
        self._read_json()  # tolerate (and ignore) an optional request body
        self._send(200, status_payload(self._trusted_channel()))

    def _version(self):
        self._read_json()
        self._send(200, version_payload())

    def _ui_version(self):
        self._send_text(200, UI_VERSION)

    def _ui_status(self):
        """The UI's readiness probe on the tile: the ViVeSecBox frame relays only
        /api/v1/ui/*. The user's view of /api/v1/status, never a presence poll."""
        self._read_json()
        WARMUP.nudge()
        self._send(200, status_payload(trusted=False, presence=False))

    def _ui_app(self, path):
        """The tile bootloader's UI app (P8): the same for everybody, so no user
        is needed, but only the paired ViVeSecBox gets it (mutual TLS)."""
        status, body, content_type, cache = 404, None, None, None
        if integration.vivesecbox_surfaces(INTEGRATION) and self._is_mutual_tls():
            status, body, content_type, cache = ui_app.serve(ui_app.APP_DIR, path)
        if body is None:
            self._send(status, {"ok": False, "error": "app not ready" if status == 503 else "not found"})
            return
        self._send_bytes(200, content_type, body, {"Cache-Control": cache})

    def _matrix_relay(self):
        """The Matrix AI's calls from the Office AI tile, relayed to the tunnel
        gateway (matrix_relay.py). Only the paired ViVeSecBox over mutual TLS:
        anywhere else, or without a relay, the path does not exist."""
        if not (TWO_CHANNEL and self._is_mutual_tls() and MATRIX_RELAY.enabled):
            self._read_body()
            self._send(404, {"ok": False, "error": "Not found: %s" % self.path})
            return
        user = (self.headers.get("VVS-User") or "").strip()
        if user.casefold().startswith(identity.LOCAL_USER_PREFIX):
            self._read_body()
            self._refuse_identity("a ViVeSecBox user in the local namespace")
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0 or length > matrix_relay.MAX_BODY:
            self._send(413 if length > 0 else 400, {"ok": False, "error": "bad request body"})
            self.close_connection = True
            return
        body = self._read_body()
        if len(body) > matrix_relay.MAX_BODY:
            self._send(413, {"ok": False, "error": "request body too large"})
            return
        if self._errors_asked:
            # The gateway behind answers the page: it reads the same request.
            body = b"{" + ERRORS_FIELD + (b"," + body[1:] if body[1:2] != b"}" else body[1:])
        MATRIX_RELAY.forward(self, body)

    def _ui_init(self):
        # Accepted even without a drive so the app loads and can say so; every
        # drive-bound call then answers 403 no_drive. A bare prefix with
        # granted drives already arrives here as the first of them.
        vvs = self._read_vvs(need_drive=False)
        if vvs is None:
            return
        user, drive = vvs
        selected = not _no_drive(drive)
        caller = self._caller
        info = _directory_info(caller)
        self._access()
        account = _vvs_account(caller)
        # The embedded UI cannot learn its drive any other way: the box injects
        # VVS-Drive as a header and the browser never sees it.
        self._send(200, {"ok": True, "accepted": True,
                         "drive": drive if selected else "",
                         "drive_selected": selected, "user": user,
                         "session": self.headers.get("VVS-Session", ""),
                         "identity": {"source": caller.source, "upn": caller.upn,
                                      "name": caller.name,
                                      "groups": list(info.groups),
                                      "roles": list(info.roles),
                                      "directory": {"source": info.source,
                                                    "error": info.error},
                                      "clearance": acl.level_name(self._access_ctx.clearance),
                                      "acl": ACL.mode,
                                      # The local account a ViVeSecBox user acts
                                      # with here (_vvs_account), None without.
                                      "account": None if account is None else {
                                          "username": account["username"],
                                          "display_name": account["display_name"],
                                          "roles": list(account["roles"])}}})

    # -- mTLS provisioning (HTTP-only bootstrap; spec sec 1) -----------------
    def _init_prepare(self):
        try:
            csr = PROVISIONER.prepare()
        except provision.ProvisionError as e:
            # Spec: already-init is exactly 400 {"status":"already initialized"} —
            # no extra keys, the ViVeSecBox parses this body verbatim.
            if "already initialized" in str(e):
                self._send(400, {"status": "already initialized"})
            else:
                self._send(400, {"ok": False, "error": str(e)})
            return
        except Exception as e:  # noqa: BLE001
            self._send(500, {"ok": False, "error": str(e)})
            return
        self._send(200, {"server_req": csr})

    def _init_commit(self):
        payload = self._read_json()
        try:
            # client_crt is optional per aibox_more3 §2 (TLS-layer check).
            PROVISIONER.commit(payload.get("server_crt", ""),
                               payload.get("ca_crt", ""),
                               payload.get("client_crt") or None)
        except provision.ProvisionError as e:
            if "already initialized" in str(e):
                self._send(400, {"status": "already initialized"})
            else:
                self._send(400, {"ok": False, "error": str(e)})
            return
        # Provisioning verified: initialize / unlock the encrypted storage with
        # the supplied key (spec couples mTLS init with the secure storage).
        storage_key = payload.get("storage_key") or ""
        try:
            STORAGE.unlock(storage_key)
            _PRESENCE_LOST[0] = False
            _LAST_STATUS_TS[0] = time.time()
            if WATCHDOG_ENFORCES:
                _WD_ARMED[0] = True
        except storage.StorageError as e:
            # Init succeeded but the volume could not be opened; the box stays
            # initialized but locked until a later /storage/unlock.
            if TLS_ENABLED:
                _ensure_tls_listener()
            self._send(200, {"status": "ok", "ok": True, "initialized": True,
                             "storage_error": str(e),
                             "locked": STORAGE.is_locked()})
            return
        # The ViVeSecBox accepts the commit only on a string "status" == "ok".
        if TLS_ENABLED:
            _ensure_tls_listener()
        self._send(200, {"status": "ok", "ok": True, "initialized": True,
                         "locked": STORAGE.is_locked()})

    def _get_doc(self):
        payload = self._read_json()
        path = payload.get("path", "")
        # Spec: the body IS the metadata object (or null) — not an envelope.
        # The box's own rooms are not the ViVeSecBox's to sync.
        self._send(200, None if corpus.is_local(corpus.norm(str(path or ""))) else MIRROR.get(path))

    def _get_children(self):
        payload = self._read_json()
        path = payload.get("path", "")
        if corpus.is_local(corpus.norm(str(path or ""))):
            self._send(200, [])
            return
        self._send(200, [entry for entry in MIRROR.get_children(path)
                         if not corpus.is_local(entry.get("path") or "")])

    # -- sync writes (translated to the RAG contract) ------------------------
    def _upsert_dir(self):
        if self._locked_guard():
            return
        payload = self._read_json()
        path = payload.get("path", "")
        corpus_id = corpus.corpus_id_of_box_path(path)
        changed = self._store_sync_acl(payload, path)
        try:
            rag_post_json("/index/upsert/directory",
                          {"corpus_id": corpus_id, "tenant_id": TENANT_ID,
                           "path": path, "metadata": {"file": False},
                           "acl": _flat_acl(path)})
        except Exception:
            if changed:
                # A retry finds the mirror unchanged and would skip the push.
                _acl_resync_needed()
            raise
        MIRROR.upsert(path, file=False, mtime=None, size=None)
        if changed:
            _acl_changed(path)
        self._send(200, {"ok": True})

    def _store_sync_acl(self, payload, path):
        """Keep the node ACL a sync call carried (E03). A missing `acl` key
        leaves the stored one alone -- today's ViVeSecBox never sends it --
        and `"acl": null` clears it. True when the stored ACL changed."""
        if not isinstance(payload, dict) or "acl" not in payload:
            return False
        node = acl.canonical(payload.get("acl"))
        if node is not None and node.get("invalid"):
            sys.stderr.write("[adapter] acl: malformed ACL for %r -> subtree hidden\n" % path)
        return MIRROR.set_acl(path, node)

    def _upsert_acl(self):
        """ACL-only sync (proposed contract): a permission change on an
        unchanged file or folder, without re-uploading any content."""
        if self._locked_guard():
            return
        payload = self._read_json()
        path = corpus.norm(str(payload.get("path") or ""))
        corpus.corpus_id_of_box_path(path)
        if any(part == ".." for part in path.split("/")):
            raise ValueError("path must not contain '..'")
        if "acl" not in payload:
            raise ValueError("Missing 'acl'")
        changed = self._store_sync_acl(payload, path)
        if changed:
            _acl_changed(path)
        self._send(200, {"ok": True, "changed": changed})

    def _check(self):
        if self._locked_guard():
            return
        payload = self._read_json()
        path = payload.get("path", "")
        size = payload.get("size")
        mtime = payload.get("mtime")
        corpus_id = corpus.corpus_id_of_box_path(path)
        content_type = resolve_content_type(path, payload.get("head"), payload.get("content_type"))
        changed = self._store_sync_acl(payload, path)
        flat = _flat_acl(path)
        try:
            res = rag_post_json("/index/upsert/file/check",
                                {"corpus_id": corpus_id, "tenant_id": TENANT_ID,
                                 "path": path, "size": size, "mtime": mtime,
                                 "content_type": content_type,
                                 "head": payload.get("head"),
                                 "acl": flat})
        except Exception:
            if changed:
                _acl_changed(path)
            raise
        # Per ViVeSec v2: record the file metadata regardless of the token.
        MIRROR.upsert(path, file=True, mtime=mtime, size=size)
        if changed:
            # The indexed copy keeps its old ACL until the content arrives.
            _acl_changed(path)
        token = res.get("token")
        if token:
            # The token carries `flat` into the index; _content re-checks it.
            _TOKEN_PATHS[token] = (path, flat)
        self._send(200, {"ok": True, "token": token, "reason": res.get("reason")})

    def _content(self, token):
        if self._locked_guard():
            return
        raw = self._read_raw()
        res = rag_post_raw("/index/upsert/file/content/" + token, raw)
        pending = _TOKEN_PATHS.pop(token, None)
        if pending is not None and _flat_acl(pending[0]) != pending[1]:
            # The ACL changed between the check and the upload: the commit just
            # wrote the older one, so the current one goes in after it.
            _acl_changed(pending[0])
        if pending is not None and res.get("doc_id"):
            GRAPH_FORWARD.file(pending[0], corpus.corpus_id_of_path(pending[0]),
                               res["doc_id"], raw)
            _doc_questions_touch(pending[0])
        self._send(200, {"ok": True, "chunks": res.get("chunks"),
                         "doc_id": res.get("doc_id"), "pages": res.get("pages")})

    def _drop_tree(self):
        # aibox_more3 §2 retry-consistency: the vector store is dropped FIRST,
        # the metadata mirror second; both operations are idempotent, so if a
        # timeout hits between the two, a retried call converges (bottom-up).
        if self._locked_guard():
            return
        payload = self._read_json()
        path = payload.get("path", "")
        keep_exact = bool(payload.get("keep_exact", False))
        corpus_id = corpus.corpus_id_of_box_path(path)
        res = rag_post_json("/index/drop/tree",
                            {"corpus_id": corpus_id, "tenant_id": TENANT_ID,
                             "path": path, "keep_exact": keep_exact})
        MIRROR.drop_tree(path, keep_exact)
        GRAPH_FORWARD.drop_tree(path, corpus_id, keep_exact)
        _doc_questions_touch(path)
        self._send(200, {"ok": True, "removed": res.get("deleted_documents", 0),
                         "deleted_pages": res.get("deleted_pages", 0),
                         "deleted_chunks": res.get("deleted_chunks", 0)})

    # -- agentic query (VVS-Drive hard filter = corpus isolation) ------------
    def _read_query(self, payload):
        """Validate the VVS-Drive header + query body shared by the sync and
        async UI paths. Returns (user, drive, query, top_k, lang, action, mode,
        files, params, agent) or None (after having sent the appropriate
        400)."""
        vvs = self._read_vvs()
        if vvs is None:
            return None
        user, drive = vvs
        query = (payload.get("query") or payload.get("question") or "").strip()
        if not query:
            self._send(400, {"ok": False, "error": "Missing 'query'"})
            return None
        if APP_MODE == APP_ANALYST:
            requested = str(payload.get("action") or "").strip().lower()
            if requested and requested != "analyze":
                self._send(403, {"ok": False,
                                 "error": "quick actions are not available on this box"})
                return None
            # A typed "/summary" is just text here: every message goes to the chat.
            # The one action kept is the full analysis of one document (E10a),
            # started from a cited document.
            action, mode = ("analyze", None) if requested else (None, None)
        else:
            action, mode, query = parse_action(payload, query)
        if action in _BARE_QUERY and not query:
            # bare "#action": still retrievable — aim at the task's material.
            query = _BARE_QUERY[action]
        top_k = int(payload.get("top_k") or _DEFAULT_TOP_K.get(action, 4))
        files = payload.get("files")
        files = [str(f) for f in files if f] if isinstance(files, list) else []
        params = {k: str(payload.get(k)).strip() for k in _PARAM_KEYS
                  if payload.get(k)}
        agent = (str(payload.get("agent") or "")).strip().lower() or None
        return (user, drive, query, top_k, payload.get("lang"), action, mode,
                files, params, agent)

    def _scope_for(self, user, drive, payload):
        """Resolved scope, narrowed by the body's optional `drives` list.
        Returns None after sending 403 when the client named a drive it was
        not entitled to -- the selection may only ever narrow."""
        resolved = _resolve_scope(self.headers, user, drive, self._caller)
        requested = payload.get("drives")
        if not isinstance(requested, list) or not requested:
            return resolved
        try:
            return resolved.narrow([str(d) for d in requested if d])
        except ValueError as e:
            self._send(403, {"ok": False, "error": str(e)})
            return None

    def _purpose_for(self, payload, issue=True):
        """The request's purpose ({} when none is needed), or None after the
        refusal: 428 when one is required but missing, 400 when it is not
        acceptable, 503 when it is required and the query log cannot be written.

        `case_mode` (casenum.py): "new" -- the box issues the next number of
        the app's numbering now, at the first question or task of the case (a
        `case_ref` sent with it is ignored; the number goes back as
        `case_ref_issued`); "existing" -- the `case_ref` sent is checked
        against the template (or the register: a number issued earlier);
        absent -- as "existing" when a `case_ref` is sent. `issue` False (a
        request that only proposes, nothing runs): "new" is accepted, no
        number is taken yet."""
        config = _purpose()
        case_mode = payload.get("case_mode")
        if case_mode in (None, ""):
            case_mode = None
        elif case_mode not in ("new", "existing"):
            self._send(400, {"ok": False, "error": "case_mode_invalid",
                             "message": "case_mode must be new or existing"})
            return None
        new_case = False
        asks_case = config["mode"] != "off" and "case_ref" in purpose.offered(config)
        user = getattr(getattr(self, "_caller", None), "user", None) or ""
        if asks_case and config.get("numbering") is not None:
            register = _case_register()
            app = COMPANY.app_key

            def known(ref):
                # A number issued earlier passes only when it is the caller's to name.
                return register.known(ref, app, None if self._is_leader() else user)
            config = dict(config, known=known if register is not None else None)
        if case_mode == "new" and asks_case:
            if config.get("numbering") is None or _case_register() is None:
                self._send(400, {"ok": False, "error": "case_numbering_off",
                                 "message": "this app issues no case numbers",
                                 "purpose": purpose.public(config)})
                return None
            new_case = True
            payload = dict(payload, case_ref=config.get("example") or "")
        elif case_mode == "existing" and asks_case and \
                not " ".join(str(payload.get("case_ref") or "").split()):
            self._send(400, {"ok": False, "error": "purpose_invalid", "reason": "case_ref_empty",
                             "field": "case_ref", "message": "an existing case needs its number",
                             "purpose": purpose.public(config)})
            return None
        try:
            bound = purpose.parse(payload, config)
        except purpose.PurposeError as e:
            body = {"ok": False, "error": e.code, "message": str(e),
                    "purpose": purpose.public(config)}
            if e.reason:
                body.update(reason=e.reason, field="legal_basis"
                            if e.reason.startswith("legal_basis") else "case_ref")
            self._send(428 if e.code == "purpose_required" else 400, body)
            return None
        if config["mode"] == "required" and not QUERY_LOG.available():
            self._send(503, {"ok": False, "error": "query log unavailable"})
            return None
        if new_case:
            bound.pop("case_ref", None)
            if not issue:
                return bound
            try:
                bound["case_ref"] = _case_register().issue(
                    config["numbering"], COMPANY.app_key, user, _case_day())
            except (casenum.CaseNumberError, OSError) as e:
                sys.stderr.write("[adapter] case number not issued: %s\n" % e)
                self._send(503, {"ok": False, "error": "case_number_unavailable"})
                return None
            self._case_issued = bound["case_ref"]
        elif bound.get("case_ref") and issue:
            register = _case_register()
            if register is not None:
                try:
                    register.note(bound["case_ref"], COMPANY.app_key, user)
                except OSError as e:
                    # The list of earlier cases misses it; the request goes on.
                    sys.stderr.write("[adapter] case register: %s\n" % e)
        return bound

    def _profile_for(self, payload, action):
        try:
            return chat_policy.resolve(payload.get("profile"), action)
        except PermissionError as error:
            self._send(403, {"ok": False, "error": str(error)})
        except ValueError as error:
            self._send(400, {"ok": False, "error": str(error)})
        return None

    @staticmethod
    def _thread_scope(req_scope, profile):
        """History namespace of the named threads: the ENTITLED scope, so the
        list does not change with the drive selection; each thread carries its
        own selection instead (Scope.selection)."""
        return chat_policy.history_scope(req_scope.base.session_scope, profile)

    def _other_thread_scopes(self, user, req_scope, profile):
        """[(namespace, roots)] of the caller's other namespaces of this profile
        (R-K10): the entitled scope moves with how the tile is opened, the
        threads of the earlier scopes must not vanish with it. Roots an earlier
        build did not record are recovered from this request's drives and kept;
        roots is None where they cannot be (such threads stay hidden)."""
        current = self._thread_scope(req_scope, profile)
        pool = req_scope.base.drive_roots
        out = []
        for namespace, roots in SESSIONS.namespaces(user):
            if namespace == current:
                continue
            inner = thread_scopes.base_scope(namespace, profile)
            if inner is None:
                continue
            if roots and not thread_scopes.matches(inner, roots):
                roots = None
            if not roots:
                roots = thread_scopes.infer_roots(inner, pool)
                if roots:
                    SESSIONS.remember_roots(user, namespace, roots)
            out.append((namespace, tuple(roots) if roots else None))
        return out

    def _locate_thread(self, user, req_scope, profile, conversation_id):
        """(namespace, drive selection) of the caller's named thread, or None
        when it does not exist for this request. A thread of another namespace
        comes with the selection it may be continued under here
        (thread_scopes.thread_view), None when it must stay hidden."""
        current = self._thread_scope(req_scope, profile)
        SESSIONS.remember_roots(user, current, req_scope.base.drive_roots)
        selection = SESSIONS.selection(user, current, conversation_id)
        if selection is not None:
            return current, selection
        if not conversations.valid_id(conversation_id) \
                or conversation_id == conversations.DEFAULT_ID:
            return None
        allowed = req_scope.base.drive_roots
        for namespace, roots in self._other_thread_scopes(user, req_scope, profile):
            stored = SESSIONS.selection(user, namespace, conversation_id) if roots else None
            if stored is None:
                continue
            drives = thread_scopes.thread_view(stored, roots, allowed)
            return None if drives is None else (namespace, drives)
        return None

    def _thread_list(self, user, req_scope, profile):
        """(threads, hidden): this namespace's threads, then those of the other
        namespaces that may be shown here, newest first; and how many of the
        caller's threads of this profile stay hidden because they were built
        over drives this request does not cover (the list says so)."""
        current = self._thread_scope(req_scope, profile)
        SESSIONS.remember_roots(user, current, req_scope.base.drive_roots)
        items = SESSIONS.list(user, current)
        seen = {item["id"] for item in items}
        allowed = req_scope.base.drive_roots
        hidden = 0
        for namespace, roots in self._other_thread_scopes(user, req_scope, profile):
            for entry in SESSIONS.list(user, namespace):
                if entry["id"] == conversations.DEFAULT_ID or entry["id"] in seen:
                    continue
                drives = None if roots is None else \
                    thread_scopes.thread_view(entry.get("drives"), roots, allowed)
                if drives is None:
                    hidden += 1
                    continue
                items.append(dict(entry, drives=drives))
                seen.add(entry["id"])
        items.sort(key=lambda entry: entry.get("updated_ts") or 0, reverse=True)
        return items, hidden

    def _conversation_for(self, payload, user, req_scope, profile):
        """The thread a /ui/query or /ui/ask addresses: the body's optional
        `conversation_id`, validated against the caller's (user, scope, profile)
        namespace. Returns (None, None) for the default thread, (id, history
        namespace) for a named thread, or False after the refusal was sent:
        404 for an id from another user, scope or profile (it does not exist as
        far as this caller is concerned, fail-closed like jobs), 409 when the
        thread was started with a different drive selection -- its history
        must not reach a scope it was not built in."""
        conversation_id = str(payload.get("conversation_id") or "").strip()
        if not conversation_id or conversation_id == conversations.DEFAULT_ID:
            return None, None
        located = self._locate_thread(user, req_scope, profile, conversation_id)
        if located is None:
            self._send(404, {"ok": False, "error": "unknown conversation_id"})
            return False
        thread_scope, selection = located
        if selection != req_scope.selection:
            self._send(409, {"ok": False, "error": "conversation_scope_mismatch",
                             "drives": selection})
            return False
        return conversation_id, thread_scope

    def _query(self):
        if self._locked_guard():
            return
        payload = self._read_json()
        parsed = self._read_query(payload)
        if parsed is None:
            return
        req_scope = self._scope_for(parsed[0], parsed[1], payload)
        if req_scope is None:
            return
        profile = self._profile_for(payload, parsed[5])
        if profile is None:
            return
        thread = self._conversation_for(payload, parsed[0], req_scope, profile)
        if thread is False:
            return
        conversation_id, thread_scope = thread
        bound = self._purpose_for(payload)
        if bound is None:
            return
        _case_on_thread(parsed[0], req_scope, profile, conversation_id, thread_scope, bound)
        try:
            result = _answer(*parsed, req_scope=req_scope, profile=profile,
                             conversation_id=conversation_id, access=self._access(),
                             thread_scope=thread_scope)
        except RagError as e:
            self._send(e.status, _chat_rag_error(e, parsed[4], parsed[2]))
            return
        if not _log_query(parsed[0], parsed[1], req_scope, parsed[5] or "ask", bound, parsed[2],
                          _answer_summary(result), access=self._access()):
            self._send(503, {"ok": False, "error": "query log unavailable"})
            return
        self._send(200, result)

    # -- async UI channel: submit a job, then long-poll for it (spec sec 2.4) -
    def _ask(self):
        if self._locked_guard():
            return
        payload = self._read_json()
        if "task" in payload:
            self._task_submit(payload)
            return
        parsed = self._read_query(payload)
        if parsed is None:
            return
        job_id = uuid.uuid4().hex
        user, drive = parsed[0], parsed[1]
        req_scope = self._scope_for(user, drive, payload)
        if req_scope is None:
            return
        profile = self._profile_for(payload, parsed[5])
        if profile is None:
            return
        thread = self._conversation_for(payload, user, req_scope, profile)
        if thread is False:
            return
        conversation_id, thread_scope = thread
        bound = self._purpose_for(payload)
        if bound is None:
            return
        _case_on_thread(user, req_scope, profile, conversation_id, thread_scope, bound)
        history_snapshot = SESSIONS.history(
            user, thread_scope or chat_policy.history_scope(req_scope.session_scope, profile),
            conversation_id)
        # Where the request was STARTED decides where its result belongs: a chat
        # question answers in the conversation, a quick action in the job list.
        origin = (str(payload.get("origin") or "chat")).strip().lower()
        if origin not in ("chat", "background"):
            origin = "chat"
        request = {"query": parsed[2], "top_k": parsed[3], "lang": parsed[4],
                   "action": parsed[5], "mode": parsed[6], "files": parsed[7],
                   "params": parsed[8], "agent": parsed[9],
                   "scope_drives": list(req_scope.drive_roots),
                   "origin": origin, "history": history_snapshot, "profile": profile,
                   "conversation_id": conversation_id, "thread_scope": thread_scope,
                   "access": self._access().to_dict(), "purpose": bound}
        if (_office_agent_on() and parsed[5] is None and origin == "chat"
                and payload.get("suggest") is not False):
            # E30 A8b: the worker may take the message for a task. The user's
            # switch: chat (the default, also for anything unknown) answers and
            # may offer a task; task makes the proposal the turn (R-M3).
            request["suggest"] = True
            request["office_mode"] = (OFFICE_MODE_TASK if payload.get("office_mode")
                                      == OFFICE_MODE_TASK else OFFICE_MODE_CHAT)
        action, mode = parsed[5], parsed[6]
        heavy = action is not None and not (action == "search" and mode == "files")
        if heavy and HEAVY_SCHEDULER.draining():
            self._send(*_DRAINING_REFUSAL)
            return
        JOBS.create(job_id, user, drive, request)
        WARMUP.nudge()
        queue_position = None
        if heavy:
            try:
                queue_position = HEAVY_SCHEDULER.submit(
                    job_id, user, drive, (job_id,) + parsed + (history_snapshot,))
            except scheduler.QueueFull as e:
                _drop_refused(user, drive, job_id)
                if isinstance(e, scheduler.Draining):
                    self._send(*_DRAINING_REFUSAL)
                else:
                    self._send(429, {"ok": False, "error": str(e)})
                return
        else:
            threading.Thread(target=_job_worker,
                             args=(job_id,) + parsed + (history_snapshot,),
                             daemon=True).start()
        self._send(202, {"ok": True, "job_id": job_id, "status": "pending",
                         "job_status": "queued",
                         "queue_position": queue_position,
                         "conversation_id": conversation_id})

    def _poll(self):
        payload = self._read_json()
        job_id = payload.get("job_id") or ""
        identity = self._read_vvs()
        if identity is None:
            return
        user, drive = identity
        job = JOBS.get(user, drive, job_id)
        if job is None:
            self._send(404, {"ok": False, "status": "unknown",
                             "error": "unknown job_id"})
            return
        if llm.LLM_API == "openai":
            WARMUP.nudge()
        timeout = payload.get("timeout")
        timeout = LONGPOLL_SECONDS if timeout is None else float(timeout)
        timeout = max(0.0, min(timeout, LONGPOLL_MAX))
        job = JOBS.wait(user, drive, job_id, timeout)
        if job.get("status") not in ("done", "error", "cancelled", "interrupted"):
            phase = job.get("progress_phase")
            if (job.get("progress_chars") or 0) > 0:
                if phase == "model_loading":
                    phase = None
            elif WARMUP.loading() and (llm.LLM_API == "openai" or not phase):
                phase = "model_loading"
            self._send(200, {"ok": True, "status": "pending", "job_id": job_id,
                             "job_status": job.get("status"),
                             "progress_chars": job.get("progress_chars", 0),
                             "progress_tokens": job.get("progress_tokens", 0),
                             "progress_phase": phase,
                             "progress_done": job.get("progress_done", 0),
                             "progress_total": job.get("progress_total", 0),
                             "queue_position": _task_position(job, user, drive),
                             "gpu_wait": job.get("gpu_wait")})
            return
        code = job.get("code") or (200 if job.get("status") in
                       ("done", "cancelled", "interrupted") else 500)
        result = job.get("result") or {"ok": False, "error": job.get("error")}
        if isinstance(result, dict):
            result = dict(result)
            result["status"] = job.get("status")
            result["job_id"] = job_id
        self._send(code, result)

    def _jobs_list(self, query=None):
        """The caller's background jobs; with ?origin=chat their chat questions
        instead, so a reloaded page can follow a long answer still running.
        `case_ref` keeps the jobs of that case (casenum.py; exact, any case).
        POST /ui/jobs/list takes both in its JSON body (the tile drops a GET's
        query string)."""
        identity = self._read_vvs()
        if identity is None:
            return
        user, drive = identity
        if self.command == "POST":
            payload = self._read_json()
            payload = payload if isinstance(payload, dict) else {}
            origin, case_ref = payload.get("origin"), payload.get("case_ref")
        else:
            params = urllib.parse.parse_qs(query or "")
            origin = (params.get("origin") or ["background"])[0]
            case_ref = (params.get("case_ref") or [None])[0]
        origin = "chat" if origin == "chat" else "background"
        case_key = " ".join(str(case_ref or "").split()).casefold()
        jobs = []
        listed = JOBS.list(user, drive)
        past = task_estimate.durations(listed) if origin == "background" else []
        now = time.time()
        for job in listed:
            request = job.get("request") or {}
            if (request.get("origin") or "chat") != origin:
                continue
            job_case = (request.get("purpose") or {}).get("case_ref")
            if case_key and str(job_case or "").casefold() != case_key:
                continue
            position = _task_position(job, user, drive)
            jobs.append({"estimate": task_estimate.estimate(job, position, past, now)
                         if request.get("kind") == office_task.KIND else None,
                         "job_id": job.get("job_id"), "status": job.get("status"),
                         "kind": request.get("kind"), "case_ref": job_case,
                         "task_status": (job.get("result") or {}).get("task_status"),
                         "action": request.get("action"), "query": request.get("query"),
                         # R-M13: a task answered goes on in `answered_by` (one row
                         # per task in the list); a refinement shows its task's title.
                         "answered_by": job.get("task_answered_by"),
                         "title": request.get("task_title"),
                         "refines": request.get("refines"),
                         # F2: a scheduled run, and how it ended (saved, skipped...)
                         "schedule_id": request.get("schedule_id"),
                         "schedule": job.get("schedule_run"),
                         "conversation_id": request.get("conversation_id"),
                         # Only the count: a stopped analysis (E10a) takes its file
                         # list from /ui/jobs/get when it is run again, so the
                         # 3-second list poll stays small.
                         "file_count": len(request.get("files") or []),
                         "created": job.get("created"), "started": job.get("started"),
                         "finished": job.get("finished"), "seen_ts": job.get("seen_ts"),
                         "error": job.get("error"),
                         "progress_chars": job.get("progress_chars", 0),
                         "progress_tokens": job.get("progress_tokens", 0),
                         "progress_phase": job.get("progress_phase"),
                         "progress_done": job.get("progress_done", 0),
                         "progress_total": job.get("progress_total", 0),
                         "cancel_requested": bool(job.get("cancel_requested")),
                         "queue_position": position})
        body = {"ok": True, "jobs": jobs}
        if origin == "background":
            body["elsewhere"] = self._tasks_elsewhere(user, drive)
        self._send(200, body)

    def _tasks_elsewhere(self, user, drive):
        """[{drive, count}] of the caller's tasks kept under its other granted
        drives (R-K10). Tasks belong to the drive they were started on, so a
        tile opened from another drive does not list them; the list says where
        they are instead of looking as if they were gone. Only drives the
        caller may read now, and only its own tasks, are counted."""
        try:
            resolved = _resolve_scope(self.headers, user, drive, self._caller)
        except ValueError:
            return []
        visible = _visible(self._access())
        out = []
        for root in resolved.drive_roots:
            if root == resolved.active_root or not visible(root):
                continue
            count = sum(1 for job in JOBS.list(user, root) if JOBS.is_task(job))
            if count:
                out.append({"drive": root, "count": count})
        return out

    def _jobs_get(self):
        payload = self._read_json()
        identity = self._read_vvs()
        if identity is None:
            return
        user, drive = identity
        job = JOBS.get(user, drive, payload.get("job_id") or "")
        if job is None:
            self._send(404, {"ok": False, "error": "unknown job_id"})
            return
        self._send(200, {"ok": True, "job": job})

    def _jobs_seen(self):
        payload = self._read_json()
        identity = self._read_vvs()
        if identity is None:
            return
        user, drive = identity
        job = JOBS.mark_seen(user, drive, payload.get("job_id") or "")
        if job is None:
            self._send(404, {"ok": False, "error": "unknown job_id"})
            return
        self._send(200, {"ok": True, "job_id": job.get("job_id"),
                         "seen_ts": job.get("seen_ts")})

    def _jobs_cancel(self):
        payload = self._read_json()
        identity = self._read_vvs()
        if identity is None:
            return
        user, drive = identity
        job_id = payload.get("job_id") or ""
        job = JOBS.get(user, drive, job_id)
        if job is None:
            self._send(404, {"ok": False, "error": "unknown job_id"})
            return
        if (job.get("request") or {}).get("kind") == office_task.KIND:
            state = TASKS.cancel(job_id, user, drive)
            # The model slot the task waits for or holds now.
            HEAVY_SCHEDULER.cancel(job_id, user, drive)
        else:
            state = HEAVY_SCHEDULER.cancel(job_id, user, drive)
        if state == "queued":
            job = JOBS.cancel_queued(user, drive, job_id)
            self._send(200, {"ok": True, "job_id": job_id,
                             "status": job.get("status")})
            return
        if state == "running" or job.get("status") == "running":
            JOBS.request_cancel(user, drive, job_id)
            self._send(202, {"ok": True, "job_id": job_id, "status": "running",
                             "cancel_requested": True})
            return
        self._send(409, {"ok": False, "job_id": job_id,
                         "status": job.get("status"),
                         "error": "only queued jobs can be cancelled"})

    def _jobs_delete(self):
        payload = self._read_json()
        identity = self._read_vvs()
        if identity is None:
            return
        user, drive = identity
        job_id = payload.get("job_id") or ""
        outcome = JOBS.delete(user, drive, job_id)
        if outcome is None:
            self._send(404, {"ok": False, "error": "unknown job_id"})
            return
        if outcome == "active":
            self._send(409, {"ok": False, "job_id": job_id,
                             "error": "cancel the job before deleting it"})
            return
        self._send(200, {"ok": True, "job_id": job_id, "deleted": True})

    # -- conversations: persistent threads per (user, scope, profile) (F1) ----
    # All POST with the parameters in the body: the ViVeSecBox tunnel drops the
    # query string (measured 2026-09-10). An id that belongs to another user,
    # scope or profile is reported as unknown (404), never as forbidden.
    def _conversation_scope(self, payload):
        """(user, thread namespace, drive selection, request scope, profile) of
        the caller for the
        thread endpoints, or None after the error was sent. The namespace is
        the entitled scope, so the list shows every thread whatever drives are
        selected now; the profile namespaces it exactly as it does for the chat
        history (chat_policy.history_scope). The list and the thread calls also
        reach the caller's threads of earlier scopes (_locate_thread, R-K10).
        The body's `drives` is validated
        like on a query and is what a new thread is started with."""
        if self._locked_guard():
            return None
        identity = self._read_vvs()
        if identity is None:
            return None
        user, drive = identity
        req_scope = self._scope_for(user, drive, payload)
        if req_scope is None:
            return None
        profile = self._profile_for(payload, None)
        if profile is None:
            return None
        return (user, self._thread_scope(req_scope, profile), req_scope.selection,
                req_scope, profile)

    @staticmethod
    def _conversation_id_of(payload):
        conversation_id = str(payload.get("conversation_id") or "").strip()
        return conversation_id if conversations.valid_id(conversation_id) else ""

    def _conversation_located(self, owner, payload):
        """(id, namespace, selection) of the thread the body names, or None. The
        default thread is always this namespace's own (selection None: its record
        tells)."""
        conversation_id = self._conversation_id_of(payload)
        if not conversation_id:
            return None
        if conversation_id == conversations.DEFAULT_ID:
            return conversation_id, owner[1], None
        located = self._locate_thread(owner[0], owner[3], owner[4], conversation_id)
        return None if located is None else (conversation_id,) + located

    def _conversations_list(self):
        payload = self._read_json()
        owner = self._conversation_scope(payload)
        if owner is None:
            return
        threads, hidden = self._thread_list(owner[0], owner[3], owner[4])
        self._send(200, {"ok": True, "conversations": threads, "hidden": hidden})

    def _conversations_create(self):
        payload = self._read_json()
        owner = self._conversation_scope(payload)
        if owner is None:
            return
        title = str(payload.get("title") or "").strip()
        created = SESSIONS.create(owner[0], owner[1], title=title or None, drives=owner[2])
        SESSIONS.remember_roots(owner[0], owner[1], owner[3].base.drive_roots)
        self._send(200, {"ok": True, "conversation": created})

    def _conversations_get(self):
        payload = self._read_json()
        owner = self._conversation_scope(payload)
        if owner is None:
            return
        located = self._conversation_located(owner, payload)
        conversation = None if located is None else SESSIONS.get(owner[0], located[1], located[0])
        if conversation is None:
            self._send(404, {"ok": False, "error": "unknown conversation_id"})
            return
        # The selection it may be continued under here (R-K10: another scope's thread).
        if located[2] is not None:
            conversation["drives"] = located[2]
        identity = self._read_vvs()
        if identity is not None:
            _turn_proposals(identity[0], identity[1], conversation["id"],
                            conversation.get("turns") or [])
        self._send(200, {"ok": True, "conversation": conversation})

    def _conversations_rename(self):
        payload = self._read_json()
        owner = self._conversation_scope(payload)
        if owner is None:
            return
        title = " ".join(str(payload.get("title") or "").split())
        if not title:
            self._send(400, {"ok": False, "error": "Missing 'title'"})
            return
        located = self._conversation_located(owner, payload)
        if located is None:
            self._send(404, {"ok": False, "error": "unknown conversation_id"})
            return
        renamed = SESSIONS.rename(owner[0], located[1], located[0], title)
        self._send(200, {"ok": True, "conversation_id": renamed["id"],
                         "title": renamed["title"]})

    def _conversations_delete(self):
        payload = self._read_json()
        owner = self._conversation_scope(payload)
        if owner is None:
            return
        located = self._conversation_located(owner, payload)
        if located is None or not SESSIONS.delete(owner[0], located[1], located[0]):
            self._send(404, {"ok": False, "error": "unknown conversation_id"})
            return
        self._send(200, {"ok": True, "conversation_id": located[0]})

    # -- ws-fs: AIBox -> ViVeSecBox file-save channel (aibox_more3 sec 1) -----
    def _read_vvs(self, need_drive=True):
        """Decode the VVS-Drive header (+ VVS-User). Returns (user, drive) or
        None after sending the refusal.

        The ViVeSecBox names a bare prefix (`/storage/drives/`) when the app
        was not opened from one of its rooms that has a drive. That is no drive
        at all, never "every
        drive under the prefix": the first drive the caller is granted
        (VVS-Other-Drives, the entitlements file, a token, or the drives the
        box hands a file over from in the user's name, drive_probe.py)
        becomes the active
        one and `self._drive_promoted` is set, so a generated file is not
        delivered to a drive the user did not open. The drive the user picked
        in the header (drive_choice.py) is active instead when it is still
        granted -- checked here on every request -- and then
        `self._drive_chosen` is set too. With nothing granted, the
        request is refused with 403 `no_drive` unless the caller only needs
        the identity (`need_drive=False`)."""
        self._drive_promoted = False
        self._drive_chosen = False
        self._drive_granted = []
        raw_drive = self.headers.get("VVS-Drive")
        if not raw_drive:
            self._send(400, {"ok": False, "error": "Missing VVS-Drive header"})
            return None
        try:
            drive = corpus.decode_vvs_drive(raw_drive)
        except ValueError as e:
            self._send(400, {"ok": False, "error": str(e)})
            return None
        caller = self._authenticate(drive)
        if caller is None:
            return None
        user = caller.user
        _log_new_identity(user, drive, raw_drive)
        if _no_drive(drive):
            granted = _granted_drives(self.headers, user, caller)
            if granted:
                chosen = drive_choice.pick(granted, DRIVE_CHOICES.get(drive_choice.key_of(caller)))
                drive = chosen or granted[0]
                self._drive_promoted = True
                self._drive_chosen = chosen is not None
                self._drive_granted = granted
            elif need_drive:
                self._send(403, {"ok": False, "error": "no_drive"})
                return None
        return user, drive

    def _ws_fs(self):
        """RFC6455 upgrade; the connection thread then serves the channel until
        the box drops it. A newer connection replaces the current one."""
        key = self.headers.get("Sec-WebSocket-Key")
        upgrade = (self.headers.get("Upgrade") or "").lower()
        if upgrade != "websocket" or not key:
            self._send(400, {"ok": False, "error": "websocket upgrade required"})
            return
        resp = ("HTTP/1.1 101 Switching Protocols\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                "Sec-WebSocket-Accept: %s\r\n\r\n" % wsfs.accept_key(key))
        self.wfile.write(resp.encode("ascii"))
        self.wfile.flush()
        self.close_connection = True
        channel = wsfs.FsChannel(self.rfile, self.wfile, on_close=WSFS.detach)
        WSFS.attach(channel)
        sys.stderr.write("[adapter] ws-fs channel connected (%s)\n"
                         % (self.client_address[0],))
        channel.serve()  # blocks on this connection thread
        sys.stderr.write("[adapter] ws-fs channel closed\n")

    def _save(self):
        """Save a generated file: render to the requested format, session store
        FIRST, then transfer over the ws-fs channel. permission / no channel ->
        the copy stays stored and is offered for download over the tunnel;
        'temporary' was already retried by the channel.

        The target is ALWAYS the active VVS-Drive, even when the read scope
        spans several drives: a generated file needs one unambiguous owner."""
        if self._locked_guard():
            return
        vvs = self._read_vvs()
        if vvs is None:
            return
        user, drive = vvs
        payload = self._read_json()
        name = (payload.get("name") or "").strip()
        if not name:
            self._send(400, {"ok": False, "error": "Missing 'name'"})
            return
        requested = payload.get("format")
        if requested and docgen.stored_format(requested) is None:
            self._send(400, {"ok": False, "error": "unsupported format: %s"
                                                   % requested})
            return
        if payload.get("content_b64"):
            # Pre-rendered bytes: stored as sent, only the name is sanitized.
            try:
                content = base64.b64decode(payload["content_b64"])
            except Exception:  # noqa: BLE001
                self._send(400, {"ok": False, "error": "invalid content_b64"})
                return
            fmt = docgen.stored_format(requested) or ""
        elif payload.get("text") is not None and docgen.stored_format(requested) == "xlsx":
            # AJ6: the answer's tables as a workbook (a plain sheet when it has none)
            fmt = "xlsx"
            content = answer_xlsx.render(
                str(payload["text"]),
                title=str(payload.get("title") or "") or docgen.name_title(name),
                lang=docgen.normalize_lang(payload.get("lang")), logo=_company_logo(),
                frame=TEMPLATES.docx_frame(), answer=payload.get("kind") == "answer")
            name = docgen.with_extension(name, fmt)
        elif payload.get("text") is not None:
            if requested and docgen.normalize_format(requested) is None:
                self._send(400, {"ok": False, "error": "format %s needs content_b64"
                                                       % requested})
                return
            content, fmt = docgen.render(str(payload["text"]), requested,
                                         title=str(payload.get("title") or "") or (
                                             docgen.name_title(name)
                                             if docgen.normalize_format(requested) == "pptx"
                                             else ""),
                                         frame=TEMPLATES.docx_frame(),
                                         lang=docgen.normalize_lang(payload.get("lang")),
                                         answer=payload.get("kind") == "answer",
                                         master=self._default_master(user, drive)
                                         if docgen.normalize_format(requested) == "pptx"
                                         else None,
                                         logo=_company_logo(),
                                         slogan=_company_slogan(docgen.normalize_lang(
                                             payload.get("lang"))),
                                         sources=docgen.clean_sources(payload.get("sources")))
            name = docgen.with_extension(name, fmt)
        else:
            self._send(400, {"ok": False, "error": "Missing 'content_b64' or 'text'"})
            return
        case_ref = payload.get("case_ref")
        if case_ref not in (None, ""):
            problem = casenum.check(case_ref)
            if problem:
                self._send(400, {"ok": False, "error": "purpose_invalid", "reason": problem,
                                 "field": "case_ref"})
                return
            # The file names the case it belongs to (casenum.py).
            name = _case_file_name(name, {"case_ref": " ".join(str(case_ref).split())})
        self._send(200, self._deliver(user, drive, name, content, fmt))

    def _drive_unnamed(self):
        """The box named no drive and the user picked none (_read_vvs promoted one)."""
        return getattr(self, "_drive_promoted", False) and \
            not getattr(self, "_drive_chosen", False)

    def _deliver(self, user, drive, name, content, fmt):
        """Store a generated file in the session store, then put it where the
        drive lives: a room the box holds itself (standalone, or a local room)
        gets it in its result folder like a task's result, a ViVeSecBox drive
        over the file channel. The reply of /ui/save (the stored copy's
        download link when the file did not get there)."""
        unnamed = self._drive_unnamed()
        if _store_holds(corpus.norm(drive)) and not unnamed:
            return _store_save(user, drive, drive, name, content, fmt, self._store_writer(),
                               _resolve_scope(self.headers, user, drive, self._caller),
                               self._access())
        return _deliver_file(user, drive, name, content, fmt, self._box_user(), unnamed)

    # -- the office agent's tasks (E30 A8) -------------------------------------
    def _task_guard(self):
        """True (after the 403) when the office agent is not available."""
        if _office_agent_on():
            return False
        self._send(403, {"ok": False, "error": "office_agent_off"})
        return True

    def _task_submit(self, payload):
        """/ui/ask with a `task`: {folders, files, params}. The pack is checked
        against the request's scope now (an outside path refuses the whole
        request) and built again when the task runs."""
        vvs = self._read_vvs()
        if vvs is None or self._task_guard():
            return
        user, drive = vvs
        query = str(payload.get("query") or payload.get("question") or "").strip()
        if not query:
            self._send(400, {"ok": False, "error": "Missing 'query'"})
            return
        if len(query) > office_task.MAX_QUERY_CHARS:
            self._send(400, {"ok": False, "error": "query_too_long"})
            return
        try:
            items, params = office_task.parse_request(payload.get("task"))
            template = office_task.parse_template(payload.get("task"))
            run = office_task.parse_run(payload.get("task"))
        except office_task.RequestError as e:
            self._send(e.status, e.as_dict())
            return
        req_scope = self._scope_for(user, drive, payload)
        if req_scope is None:
            return
        bound = self._purpose_for(payload)
        if bound is None:
            return
        request = self._task_request(query, items, params, payload.get("lang"), req_scope,
                                     bound, self._link_id(payload),
                                     follow=self._task_follow(payload, user, drive, req_scope,
                                                              query, self._link_id(payload)),
                                     template=template, run=run)
        code, body = self._task_queue(user, drive, request, req_scope)
        self._send(code, body)

    def _thread_history(self, payload, user, req_scope, conversation_id):
        """The caller's named thread a task is asked in, as the chat keeps it
        (the body's `profile` picks the namespace), or None when it cannot be
        had: no thread, an unknown thread or profile, or a thread built over
        drives this request does not cover. History never reaches a narrower
        scope, nor another user's or profile's request."""
        if not conversation_id:
            return None
        try:
            profile = chat_policy.resolve(payload.get("profile"))
        except (PermissionError, ValueError):
            return None
        located = self._locate_thread(user, req_scope, profile, conversation_id)
        if located is None:
            return None
        thread_scope, selection = located
        if selection and not set(selection) <= set(req_scope.drive_roots):
            return None
        if not selection and req_scope.selection:
            return None
        return SESSIONS.history(user, thread_scope, conversation_id)

    def _task_follow(self, payload, user, drive, req_scope, query, conversation_id,
                     continued=None):
        """The conversation a task follows (R-M7): see _follow_up."""
        return _follow_up(user, drive, query, req_scope, self._access(), conversation_id,
                          self._thread_history(payload, user, req_scope, conversation_id),
                          continued)

    @staticmethod
    def _link_id(payload):
        """The body's optional `conversation_id` as the key that links a task to
        its chat thread (the default thread: None). Only the caller's own jobs
        and proposals are ever looked up by it."""
        value = str(payload.get("conversation_id") or "").strip()
        if not value or value == conversations.DEFAULT_ID or len(value) > 128:
            return None
        return value

    def _task_request(self, query, items, params, lang, req_scope, bound,
                      conversation_id=None, proposal_id=None, follow=None, template=None,
                      run=None):
        request = {"kind": office_task.KIND, "query": query, "items": items, "params": params,
                   "lang": lang, "scope_drives": list(req_scope.drive_roots),
                   "access": self._access().to_dict(), "purpose": bound,
                   "box_user": self._box_user(), "origin": "background", "continues": None}
        request.update(template or {})
        # R-K3: how a selection over the file limit runs, and the file types it keeps.
        request.update({key: value for key, value in (run or {}).items() if value})
        if conversation_id:
            request["conversation_id"] = conversation_id
        if proposal_id:
            request["proposal_id"] = proposal_id
        for key, value in (follow or {}).items():
            if value:
                request[key] = value
        return request

    def _task_suggest(self):
        """E30 A8b: is this message a task, and on which files? A task (or
        `force`) gets a stored proposal the caller can start; nothing runs."""
        if self._locked_guard():
            return
        vvs = self._read_vvs()
        if vvs is None or self._task_guard():
            return
        user, drive = vvs
        payload = self._read_json()
        query = str(payload.get("query") or payload.get("question") or "").strip()
        if not query:
            self._send(400, {"ok": False, "error": "Missing 'query'"})
            return
        if len(query) > office_task.MAX_QUERY_CHARS:
            self._send(400, {"ok": False, "error": "query_too_long"})
            return
        req_scope = self._scope_for(user, drive, payload)
        if req_scope is None:
            return
        bound = self._purpose_for(payload, issue=False)
        if bound is None:
            return
        access = self._access()
        decision, record = _suggest(user, drive, query, req_scope, access,
                                    self._link_id(payload), force=payload.get("force") is True)
        if not _log_query(user, drive, req_scope, "task:suggest", bound, query,
                          _suggest_summary(decision, record), access=access):
            if record is not None:
                PROPOSALS.take(user, drive, record["proposal_id"])
            self._send(503, {"ok": False, "error": "query log unavailable"})
            return
        body = {"ok": True, "kind": decision["kind"], "by": decision["by"],
                "cues": decision.get("cues") or [], "proposal": None}
        if record is not None:
            body["proposal"] = office_suggest.view(record)
            body["card"] = office_suggest.card(record, payload.get("lang")
                                               or llm.detect_lang(query), _proposal_days())
        self._send(200, body)

    def _proposal_of(self, payload, take=False):
        """(user, drive, record) of the caller's pending proposal, or None after
        the refusal: another user's, another drive's, an expired or a used
        proposal does not exist for the caller."""
        vvs = self._read_vvs()
        if vvs is None or self._task_guard():
            return None
        user, drive = vvs
        pid = str(payload.get("proposal_id") or "")
        record = (PROPOSALS.take if take else PROPOSALS.get)(user, drive, pid)
        if record is None:
            self._send(404, {"ok": False, "error": "unknown proposal_id"})
            return None
        return user, drive, record

    def _task_proposal(self):
        found = self._proposal_of(self._read_json())
        if found is not None:
            self._send(200, office_suggest.view(found[2]))

    def _task_dismiss(self):
        if self._locked_guard():
            return
        found = self._proposal_of(self._read_json(), take=True)
        if found is not None:
            self._send(200, {"ok": True, "proposal_id": found[2]["proposal_id"],
                             "dismissed": True})

    def _task_start(self):
        """Start a pending proposal as a task, with the files the caller kept
        or added (`folders`, `files`; the proposal's own when neither is
        given). The paths are checked against the caller's scope now, as for
        any task; a proposal starts once."""
        if self._locked_guard():
            return
        payload = self._read_json()
        found = self._proposal_of(payload)
        if found is None:
            return
        user, drive, record = found
        chosen = {key: payload[key] for key in ("folders", "files") if key in payload}
        if not chosen:
            chosen = {"files": list(record.get("items") or [])}
        chosen["params"] = payload.get("params")
        try:
            items, params = office_task.parse_request(chosen)
            template = office_task.parse_template(payload)
            run = office_task.parse_run(payload)
        except office_task.RequestError as e:
            self._send(e.status, e.as_dict())
            return
        req_scope = self._scope_for(user, drive, payload)
        if req_scope is None:
            return
        req_scope = self._proposal_scope(req_scope, record)
        if req_scope is None:
            return
        bound = self._purpose_for(payload)
        if bound is None:
            return
        asked, refused = self._schedule_asked(user, drive, payload)
        if refused:
            return
        request = self._task_request(record.get("query") or "", items, params,
                                     payload.get("lang"), req_scope, bound,
                                     record.get("conversation_id"), record["proposal_id"],
                                     follow=self._task_follow(
                                         payload, user, drive, req_scope,
                                         record.get("query") or "",
                                         record.get("conversation_id")),
                                     template=template, run=run)
        with _TASK_LOCK:
            if PROPOSALS.get(user, drive, record["proposal_id"]) is None:
                self._send(404, {"ok": False, "error": "unknown proposal_id"})
                return
            code, body = self._task_queue(user, drive, request, req_scope)
            if code == 202:
                PROPOSALS.take(user, drive, record["proposal_id"])
                body = dict(body, proposal_id=record["proposal_id"])
        if code == 202 and asked is not None:
            # F2: switched on when the first result is approved
            view, problem = self._schedule_awaiting(user, drive, asked, body["job_id"],
                                                    record.get("query"), bound, req_scope)
            body = dict(body, schedule=view, schedule_error=problem)
        self._send(code, body)

    def _proposal_scope(self, req_scope, record):
        """The scope a proposal starts in (R-K5): the one it was made in (the
        chat's), cut to what the caller is granted now, never a wider one. A
        start that names a drive outside it is refused (403); one that names
        none gets the proposal's own. Returns None after the refusal."""
        allowed = record.get("scope_drives")
        if allowed is None:
            return req_scope
        if all(root in allowed for root in req_scope.drive_roots):
            return req_scope
        kept = [root for root in req_scope.drive_roots if root in allowed]
        if req_scope.selection or not kept:
            self._send(403, {"ok": False, "error": "out_of_scope",
                             "message": "outside the scope the proposal was made in"})
            return None
        return req_scope.narrow(kept)

    def _task_queue(self, user, drive, request, req_scope):
        """Check the named paths and the sample, and queue the task: (code, body).
        A request without a sample gets the one its files suggest (not used)."""
        items = request["items"]
        sample = office_task.sample_path(request)
        named = items + ([sample] if sample else [])
        source = _task_source(request, named)
        visible = _visible(self._access())
        try:
            office_task.check_scope(named, req_scope)
            if not source.available():
                raise workpack.WorkPackError("source_unavailable",
                                             "the file source (%s) is not available"
                                             % source.name, status=503)
            _, entries, skipped = workpack.inventory(
                source, items, req_scope, visible=visible,
                result_folder=OFFICE_TASK["result_folder"],
                exclude=[sample] if sample else ())
            if not sample and not office_task.sample_library(request):
                # V5: a request asking for its sample to be filled uses the one file the
                # selection suggests, as "use as sample" would (the rest stays data).
                picked = sample_fill.requested_sample(request.get("query"),
                                                      [entry["path"] for entry in entries])
                if picked and sample_fill.fillable(picked["path"], TEMPLATE_FILL) and \
                        any(entry["path"] != picked["path"] for entry in entries):
                    sample = picked["path"]
                    request["sample_from"] = "request"
                    _, entries, skipped = workpack.inventory(
                        source, items, req_scope, visible=visible,
                        result_folder=OFFICE_TASK["result_folder"], exclude=[sample])
            if sample:
                request["sample"] = {"path": workpack.check_file(source, sample, req_scope,
                                                                 visible)}
            elif office_task.sample_library(request):
                try:
                    TEMPLATE_LIBRARY.find(office_task.sample_library(request),
                                          library_rooms(request.get("scope_drives"),
                                                        request.get("access")))
                except template_library.LibraryError as e:
                    # find() reads no file: a broken template is found at the run and
                    # falls back to the own report there, with a notice
                    raise _library_refusal(e) or workpack.WorkPackError(
                        "library_unavailable", "the template library: %s" % e.code, [], 400)
        except workpack.WorkPackError as e:
            return e.status, dict(e.as_dict(), ok=False)
        except workpack.SourceUnavailable as e:
            return 503, {"ok": False, "error": "source_unavailable", "message": str(e)}
        except drivestore.StoreError as e:
            return e.status, {"ok": False, "error": e.code, "message": str(e)}
        if not entries:
            return 422, {"ok": False, "error": "empty",
                         "message": "the named folders hold no usable file",
                         "items": skipped[:workpack.MAX_LISTED]}
        refusal = _task_limit(request, entries)
        if refusal is not None:
            return refusal
        if not sample:
            request["suggested_sample"] = sample_fill.suggest([entry["path"]
                                                               for entry in entries])
        if TASKS.draining():
            return 409, dict(_DRAINING_REFUSAL[1])
        job_id = uuid.uuid4().hex
        JOBS.create(job_id, user, drive, request)
        try:
            position = TASKS.submit(job_id, user, drive, (job_id, user, drive))
        except scheduler.QueueFull as e:
            _drop_refused(user, drive, job_id)
            if isinstance(e, scheduler.Draining):
                return _DRAINING_REFUSAL
            return 429, {"ok": False, "error": "queue_full", "message": str(e)}
        return 202, {"ok": True, "kind": office_task.KIND, "job_id": job_id,
                     "status": "pending", "job_status": "queued", "queue_position": position,
                     "files": request.get("selected_files", len(entries)),
                     "skipped": len(skipped), "run": request.get("run"),
                     "continues": request.get("continues"), "sample": request.get("sample"),
                     "sample_from": request.get("sample_from"),
                     "suggested_sample": request.get("suggested_sample")}

    def _task_job(self, payload):
        """(user, drive, job) of the caller's task named by `job_id`, or None
        after the refusal. Another user's or another drive's job, or a job
        that is not a task, does not exist for the caller."""
        vvs = self._read_vvs()
        if vvs is None or self._task_guard():
            return None
        user, drive = vvs
        try:
            job = JOBS.get(user, drive, str(payload.get("job_id") or ""))
        except ValueError:
            job = None
        if job is None or (job.get("request") or {}).get("kind") != office_task.KIND:
            self._send(404, {"ok": False, "error": "unknown job_id"})
            return None
        return user, drive, job

    def _task_get(self):
        found = self._task_job(self._read_json())
        if found is None:
            return
        user, drive, job = found
        position = None
        if job.get("status") in ("queued", "running"):
            position = TASKS.position(job["job_id"], user, drive)
        view = office_task.view(job, position)
        view["estimate"] = task_estimate.estimate(
            job, position, task_estimate.durations(JOBS.list(user, drive)), time.time())
        view["deck_preview"] = DECK_RENDER.enabled
        self._send(200, view)

    def _task_answer(self):
        """Answer the open questions of a task that stopped at them: a new task
        runs with the answers added to its parameters, in the scope of the
        original narrowed to what the caller is entitled to now. The answer may
        add folders and files (R-M13): each must lie on a drive the caller is
        granted now (403 otherwise), which then joins the task's scope. The
        new run knows every question answered so far, with its words."""
        if self._locked_guard():
            return
        payload = self._read_json()
        found = self._task_job(payload)
        if found is None:
            return
        user, drive, job = found
        result = job.get("result") or {}
        if job.get("status") != "done" or result.get("task_status") != office_agent.QUESTION:
            self._send(409, {"ok": False, "error": "no_question",
                             "status": job.get("status")})
            return
        asked = office_task.open_questions(result)
        names = [q.get("name") for q in asked]
        try:
            answers = office_task.parse_params(payload.get("answers"), allowed=names)
            added = office_task.parse_items(payload)
        except office_task.RequestError as e:
            self._send(e.status, e.as_dict())
            return
        if not answers and not added:
            self._send(400, {"ok": False, "error": "empty", "message": "no answer was given"})
            return
        original = job.get("request") or {}
        current = _resolve_scope(self.headers, user, drive, self._caller)
        kept = [root for root in original.get("scope_drives") or []
                if root in current.drive_roots]
        if not kept:
            self._send(403, {"ok": False, "error": "out_of_scope",
                             "message": "the task's drives are no longer in your scope"})
            return
        extra = []
        for path in added:
            if workpack.invalid(path):
                self._send(400, {"ok": False, "error": "invalid_path",
                                 "message": "not a valid path: %r" % (path,),
                                 "items": [{"path": path, "reason": "invalid"}]})
                return
            root = corpus.drive_root_of_path(corpus.norm(path))
            if root is None or not current.contains_path(corpus.norm(path)):
                self._send(403, {"ok": False, "error": "out_of_scope",
                                 "message": "outside your scope: %s" % path,
                                 "items": [{"path": path, "reason": "out_of_scope"}]})
                return
            if root not in kept and root not in extra:
                extra.append(root)
        req_scope = current.narrow(kept + extra)
        if _purpose()["mode"] == "required" and not QUERY_LOG.available():
            self._send(503, {"ok": False, "error": "query log unavailable"})
            return
        items = list(dict.fromkeys(list(original.get("items") or []) + added))
        if len(items) > office_task.MAX_ITEMS:
            self._send(400, {"ok": False, "error": "too_many_items",
                             "message": "at most %d folders and files" % office_task.MAX_ITEMS})
            return
        answered = list(original.get("answered") or [])
        answered += [{"name": q.get("name"), "question": q.get("question") or "",
                      "answer": str(answers[q.get("name")])}
                     for q in asked if q.get("name") in answers]
        if added:
            answered.append({"name": "", "question": "Files the user added with the answer",
                             "answer": ", ".join(added)})
        request = dict(original, params=dict(original.get("params") or {}, **answers),
                       items=items, scope_drives=list(req_scope.drive_roots),
                       access=self._access().to_dict(), box_user=self._box_user(),
                       continues=job["job_id"],
                       answered=answered[-office_agent.MAX_ANSWERED:],
                       question_round=int(original.get("question_round") or 0) + 1,
                       added_items=list(dict.fromkeys(
                           list(original.get("added_items") or []) + added)))
        if kept != list(original.get("scope_drives") or []) or not all(
                req_scope.contains_path(path) and _visible(self._access())(path)
                for path in original.get("context_files") or []):
            # The conversation was read in a scope this one no longer covers.
            for key in ("context", "root_query", "context_files", "follows"):
                request.pop(key, None)
        with _TASK_LOCK:
            current = JOBS.get(user, drive, job["job_id"]) or {}
            if current.get("task_answered_by"):
                self._send(409, {"ok": False, "error": "answered",
                                 "answered_by": current["task_answered_by"]})
                return
            code, body = self._task_queue(user, drive, request, req_scope)
            if code == 202:
                JOBS.update(user, drive, job["job_id"], task_answered_by=body["job_id"])
        self._send(code, body)

    def _task_refine(self):
        """Refine a finished task's result (R-M9): a new task on the same files
        and parameters, whose request is the caller's new message read with the
        original request, the conversation and this task's result. The scope is
        the original's narrowed to what the caller is entitled to now; a task
        whose files the caller can no longer see is not refined."""
        if self._locked_guard():
            return
        payload = self._read_json()
        found = self._task_job(payload)
        if found is None:
            return
        user, drive, job = found
        if job.get("status") in ("queued", "running"):
            self._send(409, {"ok": False, "error": "not_finished", "status": job.get("status")})
            return
        query = str(payload.get("query") or "").strip()
        if not query:
            self._send(400, {"ok": False, "error": "Missing 'query'"})
            return
        if len(query) > office_task.MAX_QUERY_CHARS:
            self._send(400, {"ok": False, "error": "query_too_long"})
            return
        original = job.get("request") or {}
        current = _resolve_scope(self.headers, user, drive, self._caller)
        kept = [root for root in original.get("scope_drives") or []
                if root in current.drive_roots]
        req_scope = None
        if kept:
            req_scope = current if set(kept) == set(current.drive_roots) else current.narrow(kept)
        if req_scope is None or not _task_visible(job, req_scope, self._access(),
                                                  protected_ok=True):
            self._send(403, {"ok": False, "error": "out_of_scope",
                             "message": "the task's files are no longer in your scope"})
            return
        bound = self._purpose_for(payload)
        if bound is None:
            return
        try:
            template = office_task.parse_template(payload, base=original)
        except office_task.RequestError as e:
            self._send(e.status, e.as_dict())
            return
        conversation_id = original.get("conversation_id")
        request = self._task_request(
            query, list(original.get("items") or []), dict(original.get("params") or {}),
            payload.get("lang") or original.get("lang"), req_scope, bound, conversation_id,
            follow=self._task_follow(payload, user, drive, req_scope, query, conversation_id,
                                     continued=job), template=template,
            run={key: original.get(key) for key in ("run", "types")})
        request["refines"] = job["job_id"]
        # R-M13: the list names a refinement after the task it refines, not its message.
        request["task_title"] = str(original.get("task_title") or original.get("query")
                                    or "")[:office_task.MAX_QUERY_CHARS] or None
        if original.get("answered"):
            request["answered"] = list(original["answered"])
        code, body = self._task_queue(user, drive, request, req_scope)
        if code == 202:
            JOBS.update(user, drive, job["job_id"], task_refined_by=body["job_id"])
            body = dict(body, refines=job["job_id"])
        self._send(code, body)

    def _task_approve(self):
        """The caller approves the draft of a finished task; only then can it
        be saved. The approval is logged before it is recorded."""
        if self._locked_guard():
            return
        found = self._task_job(self._read_json())
        if found is None:
            return
        user, drive, job = found
        result = job.get("result") or {}
        if job.get("status") != "done" or not result.get("report") or \
                result.get("task_status") not in (office_agent.DONE, office_agent.PARTIAL):
            # K1: an empty task's report only says why; there is nothing to approve
            self._send(409, {"ok": False, "error": "no_draft", "status": job.get("status")})
            return
        with _TASK_LOCK:
            approved = (JOBS.get(user, drive, job["job_id"]) or {}).get("task_approved")
            if not approved:
                if not self._task_log(user, drive, job, "task:approve", {"ok": True}):
                    return
                approved = {"by": user, "at": time.time()}
                JOBS.update(user, drive, job["job_id"], task_approved=approved)
                STORE.event("agent_approve", user, corpus.norm(drive), job=job["job_id"])
                sys.stderr.write("[adapter] office task %s approved by %s\n"
                                 % (job["job_id"], user))
        body = {"ok": True, "job_id": job["job_id"], "approved": approved}
        if SCHEDULES.enabled():
            switched = self._schedule_approved(user, drive, job)
            if switched:
                body["schedules"] = [dict(view, error=problem) for view, problem in switched]
        self._send(200, body)

    def _task_log(self, user, drive, job, kind, summary):
        """Log one step on a task's result; False after the 503 when the log is
        required and cannot be written."""
        request = job.get("request") or {}
        summary = dict(summary, job_id=job["job_id"],
                       task_status=(job.get("result") or {}).get("task_status"))
        if _log_query(user, drive, scope.rebuild(drive, request.get("scope_drives")), kind,
                      request.get("purpose") or {}, request.get("query") or "", summary,
                      access=self._access()):
            return True
        self._send(503, {"ok": False, "error": "query log unavailable"})
        return False

    def _task_save(self):
        """Save an approved task's result: the filled sample (`output:
        "template"`, the sample's format) or the own report as DOCX or XLSX
        (`output: "report"`): into the local room (store) the task was asked in,
        under the result folder, uploaded and indexed like any upload; to a
        ViVeSecBox drive over the file channel. When the file cannot go there,
        the stored copy stays downloadable. Without `output`, the filled sample
        when there is one and the format does not ask for another."""
        if self._locked_guard():
            return
        payload = self._read_json()
        found = self._task_job(payload)
        if found is None:
            return
        user, drive, job = found
        try:
            output, fmt = _task_output_choice(job, payload.get("output"), payload.get("format"))
        except _SaveRefused as e:
            self._send(e.status, e.body)
            return
        if not job.get("task_approved"):
            self._send(409, {"ok": False, "error": "not_approved"})
            return
        available = office_task.outputs(job)
        if available and output not in available:
            self._send(409, {"ok": False, "error": "output_unavailable", "output": output,
                             "outputs": available})
            return
        report = (job.get("result") or {}).get("report") or {}
        offset = office_task.parse_offset(payload.get("utc_offset"))
        current = _resolve_scope(self.headers, user, drive, self._caller)
        try:
            content = _task_content(job, output, fmt, offset, current, self._access(),
                                    self._box_user(), lambda: self._default_master(user, drive))
        except _SaveRefused as e:
            self._send(e.status, e.body)
            return
        name = _case_file_name(office_task.result_name(report.get("title"), fmt, offset=offset),
                               (job.get("request") or {}).get("purpose"))
        digest = hashlib.sha256(content).hexdigest()
        if not self._task_log(user, drive, job, "task:save",
                              {"ok": True, "format": fmt, "output": output, "sha256": digest,
                               "size": len(content)}):
            return
        if _store_holds(corpus.norm(drive)):
            out = _store_save(user, drive, drive, name, content, fmt, self._store_writer(),
                              current, self._access())
        else:
            out = _deliver_file(user, drive, name, content, fmt, self._box_user(),
                                self._drive_unnamed())
        out = dict(out, sha256=digest, job_id=job["job_id"], output=output)
        entry = _save_entry(user, out, fmt, output, digest)
        with _TASK_LOCK:
            saves = (JOBS.get(user, drive, job["job_id"]) or {}).get("task_saves") or []
            JOBS.update(user, drive, job["job_id"], task_saves=saves + [entry])
        _save_event(user, drive, job, out, entry)
        self._send(200, out)

    def _task_preview(self):
        """The slide pictures of a task's deck (PPTX) before it is saved: built as the
        save would build it (the same output, master, scope and ACL now), drawn by the
        deck renderer. It needs no approval: it is what the user checks before it.
        404 `preview_off` without a renderer, 400 for a format that is not a deck,
        503 `preview_unavailable` when the renderer could not draw it."""
        payload = self._read_json()
        found = self._task_job(payload)
        if found is None:
            return
        user, drive, job = found
        if not DECK_RENDER.enabled:
            self._send(404, {"ok": False, "error": "preview_off"})
            return
        result = job.get("result") or {}
        if job.get("status") != "done" or not result.get("report") or \
                result.get("task_status") not in (office_agent.DONE, office_agent.PARTIAL):
            self._send(409, {"ok": False, "error": "no_draft", "status": job.get("status")})
            return
        try:
            output, fmt = _task_output_choice(job, payload.get("output"),
                                              payload.get("format") or "pptx")
        except _SaveRefused as e:
            self._send(e.status, e.body)
            return
        available = office_task.outputs(job)
        if fmt != "pptx" or (available and output not in available):
            self._send(400, {"ok": False, "error": "preview_unsupported", "output": output,
                             "format": fmt})
            return
        current = _resolve_scope(self.headers, user, drive, self._caller)
        try:
            content = _task_content(job, output, fmt,
                                    office_task.parse_offset(payload.get("utc_offset")),
                                    current, self._access(), self._box_user(),
                                    lambda: self._default_master(user, drive))
        except _SaveRefused as e:
            self._send(e.status, e.body)
            return
        pages = _deck_pictures(content)
        if pages is None:
            self._send(503, {"ok": False, "error": "preview_unavailable"})
            return
        self._send(200, {"ok": True, "job_id": job["job_id"], "output": output,
                         "format": fmt, "count": len(pages), "width": DECK_PREVIEW_WIDTH,
                         "pages": [base64.b64encode(page).decode("ascii") for page in pages]})

    # -- scheduled tasks (F2, R-M12) --------------------------------------------
    def _schedule_refused(self):
        """True after the refusal when the caller may not schedule: 403 `schedule_off`
        when the box does not schedule, 403 `schedule_unsupported` for a web account
        (first round: ViVeSecBox users only)."""
        if not _schedule_on():
            self._send(403, {"ok": False, "error": "schedule_off"})
            return True
        caller = getattr(self, "_caller", None)
        if not (_matrix_caller_ok(caller) if _matrix_schedule_on()
                else _schedule_caller_ok(caller)):
            self._send(403, {"ok": False, "error": "schedule_unsupported",
                             "message": "only a ViVeSecBox user can schedule a task yet"})
            return True
        return False

    def _schedule_guard(self):
        """(user, drive) of a caller who may schedule, or None after the refusal."""
        vvs = self._read_vvs()
        if vvs is None or (not _matrix_schedule_on() and self._task_guard()) or \
                self._schedule_refused():
            return None
        return vvs

    def _schedule_extras(self, payload, target, current=None):
        """The output fields of a request (schedule_output.fields), checked: the folder
        only in a room the box holds (a ViVeSecBox drive decides its own folder),
        the case-number rule only where case numbers are asked. None after the 400."""
        try:
            extras = schedule_output.fields(payload)
        except schedule_output.OutputError as e:
            self._send(400, {"ok": False, "error": e.code, "field": e.field, "message": str(e)})
            return None
        folder = extras.get("folder", (current or {}).get("folder"))
        if folder and target and not _store_holds(corpus.norm(target)):
            self._send(400, {"ok": False, "error": "folder_unsupported", "field": "folder",
                             "message": "a folder can be named in the box's own rooms only"})
            return None
        refusal = _schedule_case_check(extras.get("case_run"))
        if refusal is not None:
            self._send(400, refusal)
            return None
        return extras

    def _schedule_logged(self, user, drive, record, kind, bound, summary):
        """Log a change of a schedule; False after the 503."""
        request = record.get("request") or {}
        if _log_query(user, drive, scope.rebuild(drive, request.get("scope_drives")), kind,
                      bound, request.get("query") or "",
                      dict(summary, ok=True, schedule_id=record.get("schedule_id"),
                           job_id=record.get("job_id")), access=self._access()):
            return True
        self._send(503, {"ok": False, "error": "query log unavailable"})
        return False

    def _schedule_in_scope(self, user, drive, record):
        """Whether every drive the schedule needs is in the caller's scope now."""
        current = _resolve_scope(self.headers, user, drive, self._caller)
        return all(current.contains_root(root) for root in _schedule_roots(record))

    def _schedule_create(self):
        """Schedule an approved task: it runs again by the rule, its complete result
        is saved to `target` (a drive the caller is granted; default: where it was
        last saved) as `output`/`format` (default: what was last saved). In the Matrix
        a finished background task instead (_matrix_schedule_create)."""
        if self._locked_guard():
            return
        if _matrix_schedule_on():
            self._matrix_schedule_create()
            return
        payload = self._read_json()
        found = self._task_job(payload)
        if found is None:
            return
        user, drive, job = found
        if self._schedule_refused():
            return
        result = job.get("result") or {}
        if job.get("status") != "done" or not job.get("task_approved") or \
                result.get("task_status") not in (office_agent.DONE, office_agent.PARTIAL):
            self._send(409, {"ok": False, "error": "not_approved"})
            return
        try:
            rule, first_due = _schedule_rule(payload.get("recurrence"))
        except recurrence.RuleError as e:
            self._send(400, {"ok": False, "error": "invalid_recurrence", "field": e.code,
                             "message": str(e)})
            return
        try:
            fields = _schedule_from_job(user, drive, job, payload.get("output"),
                                        payload.get("format"), payload.get("target"))
        except _SaveRefused as e:
            self._send(e.status, e.body)
            return
        now = time.time()
        extras = self._schedule_extras(payload, fields["target"])
        if extras is None:
            return
        record = dict(fields, schedule_id=SCHEDULES.new_id(), created=now, recurrence=rule,
                      state=task_schedule.STATE_ACTIVE, runs=0, next_due=first_due,
                      upn=getattr(self._caller, "upn", None), durations=[], last=None,
                      pending=None, **extras)
        if not self._schedule_in_scope(user, drive, record):
            self._send(403, {"ok": False, "error": "out_of_scope",
                             "message": "a drive of the task or the target is not in your "
                                        "scope"})
            return
        limit = SCHEDULE["max_per_user"]
        if limit and SCHEDULES.count_for(user) >= limit:
            self._send(429, {"ok": False, "error": "schedule_limit", "limit": limit})
            return
        bound = self._purpose_for(payload)
        if bound is None:
            return
        if not self._schedule_logged(user, drive, record, "task:schedule:create", bound,
                                     {"recurrence": rule, "output": record["output"],
                                      "format": record["format"], "target": record["target"],
                                      **extras}):
            return
        record = SCHEDULES.create(user, drive, record)
        sys.stderr.write("[adapter] schedule %s created by %s for task %s: %s\n"
                         % (record["schedule_id"], user, job["job_id"], rule))
        self._send(200, {"ok": True, "schedule": _schedule_view(record)})

    def _matrix_schedule_create(self):
        """Schedule a finished background task of the Matrix's list: it runs again by
        the rule, its complete answer is saved as `format` (docx, pdf, pptx, md) into
        the room `target` (default: the task's room), `folder`, `name_template`;
        `case_run` the case number of each run, `notify` the outcomes marked new."""
        payload = self._read_json()
        vvs = self._schedule_guard()
        if vvs is None:
            return
        user, drive = vvs
        try:
            job = JOBS.get(user, drive, str(payload.get("job_id") or ""))
        except ValueError:
            job = None
        if job is None:
            self._send(404, {"ok": False, "error": "unknown job_id"})
            return
        template = _matrix_template(job)
        if template is None:
            self._send(409, {"ok": False, "error": "not_schedulable",
                             "message": "only a finished task of the task list can be "
                                        "scheduled"})
            return
        try:
            rule, first_due = _schedule_rule(payload.get("recurrence"))
        except recurrence.RuleError as e:
            self._send(400, {"ok": False, "error": "invalid_recurrence", "field": e.code,
                             "message": str(e)})
            return
        fmt = str(payload.get("format") or "docx").strip().lower()
        if fmt not in MATRIX_FORMATS:
            self._send(400, {"ok": False, "error": "unsupported format: %s" % fmt,
                             "field": "format", "formats": list(MATRIX_FORMATS)})
            return
        target = corpus.norm(str(payload.get("target") or "")) or \
            corpus.norm((template["scope_drives"] or [drive])[0])
        if not _store_holds(target):
            self._send(400, {"ok": False, "error": "target_unsupported", "field": "target"})
            return
        extras = self._schedule_extras(payload, target)
        if extras is None:
            return
        now = time.time()
        title = str(job.get("request", {}).get("task_title") or template["query"])
        record = dict(extras, kind=MATRIX_KIND, job_id=job["job_id"],
                      title=title[:office_task.MAX_QUERY_CHARS], request=template,
                      template_created=job.get("created"),
                      template_seconds=max(0.0, float(job.get("finished") or 0)
                                           - float(job.get("started") or 0)),
                      output=office_task.OUTPUT_REPORT, format=fmt, target=target,
                      schedule_id=SCHEDULES.new_id(), created=now, recurrence=rule,
                      state=task_schedule.STATE_ACTIVE, runs=0, next_due=first_due, upn=None,
                      durations=[], last=None, pending=None)
        if record.get("case_run") == "same" and template["purpose"].get("case_ref"):
            # every run goes on with the task's own case
            record["case_ref"] = template["purpose"]["case_ref"]
        if not self._schedule_in_scope(user, drive, record):
            self._send(403, {"ok": False, "error": "out_of_scope",
                             "message": "a room of the task or the target is not in your "
                                        "scope"})
            return
        limit = SCHEDULE["max_per_user"]
        if limit and SCHEDULES.count_for(user) >= limit:
            self._send(429, {"ok": False, "error": "schedule_limit", "limit": limit})
            return
        bound = self._purpose_for(payload, issue=False)
        if bound is None:
            return
        if not self._schedule_logged(user, drive, record, "task:schedule:create", bound,
                                     {"recurrence": rule, "format": fmt, "target": target,
                                      **extras}):
            return
        record = SCHEDULES.create(user, drive, record)
        sys.stderr.write("[adapter] schedule %s (Matrix) created by %s for task %s: %s\n"
                         % (record["schedule_id"], user, job["job_id"], rule))
        self._send(200, {"ok": True, "schedule": _schedule_view(record)})

    def _schedule_asked(self, user, drive, payload):
        """A schedule asked with a proposal's start ("Run and schedule"): (record, None)
        to keep until the first result is approved, (None, None) when none was
        asked, or (None, sent) after the refusal."""
        asked = payload.get("schedule")
        if not asked:
            return None, None
        if not isinstance(asked, dict):
            self._send(400, {"ok": False, "error": "invalid_schedule"})
            return None, True
        if self._schedule_refused():
            return None, True
        try:
            rule, _ = _schedule_rule(asked.get("recurrence"))
        except recurrence.RuleError as e:
            self._send(400, {"ok": False, "error": "invalid_recurrence", "field": e.code,
                             "message": str(e)})
            return None, True
        output = str(asked.get("output") or "").strip().lower() or None
        fmt = str(asked.get("format") or "").strip().lower() or None
        if output not in (None, office_task.OUTPUT_TEMPLATE, office_task.OUTPUT_REPORT) or (
                fmt is not None and fmt not in office_task.FORMATS):
            self._send(400, {"ok": False, "error": "unsupported format: %s" % (fmt or output)})
            return None, True
        target = corpus.norm(str(asked["target"])) if asked.get("target") else None
        if target and not _resolve_scope(self.headers, user, drive,
                                         self._caller).contains_root(target):
            self._send(403, {"ok": False, "error": "out_of_scope",
                             "message": "the target is not in your scope"})
            return None, True
        limit = SCHEDULE["max_per_user"]
        if limit and SCHEDULES.count_for(user) >= limit:
            self._send(429, {"ok": False, "error": "schedule_limit", "limit": limit})
            return None, True
        extras = self._schedule_extras(asked, target or drive)
        if extras is None:
            return None, True
        return dict({"schedule_id": SCHEDULES.new_id(), "created": time.time(),
                     "recurrence": rule,
                     "state": task_schedule.STATE_AWAITING, "next_due": None, "output": output,
                     "format": fmt, "target": target, "upn": getattr(self._caller, "upn", None),
                     "durations": [], "last": None, "pending": None}, **extras), None

    def _schedule_awaiting(self, user, drive, record, job_id, title, bound, req_scope):
        """Keep the schedule of a started proposal until its first result is approved:
        its view, or the reason it was not kept (the task runs anyway)."""
        record = dict(record, job_id=job_id, title=str(title or "")[
            :office_task.MAX_QUERY_CHARS])
        if not _log_query(user, drive, req_scope, "task:schedule:create",
                          bound, title or "", {"ok": True, "schedule_id": record["schedule_id"],
                                               "job_id": job_id,
                                               "state": task_schedule.STATE_AWAITING,
                                               "recurrence": record["recurrence"]},
                          access=self._access()):
            return None, "query log unavailable"
        return _schedule_view(SCHEDULES.create(user, drive, record)), None

    def _schedule_approved(self, user, drive, job):
        """The first result of a "Run and schedule" proposal is approved: its waiting
        schedule switches on, built from this task as if it were scheduled now.
        [(schedule view or None, refusal code or None)]."""
        lineage = _task_lineage(user, drive, job)
        waiting = [record for record in SCHEDULES.list(user, drive)
                   if record.get("state") == task_schedule.STATE_AWAITING
                   and record.get("job_id") in lineage]
        out = []
        for record in waiting:
            if not _schedule_on() or not _schedule_caller_ok(getattr(self, "_caller", None)):
                out.append((_schedule_view(record), "schedule_unsupported"))
                continue
            try:
                try:
                    fields = _schedule_from_job(user, drive, job, record.get("output"),
                                                record.get("format"), record.get("target"))
                except _SaveRefused:
                    # the asked output was not made: what this task gives
                    fields = _schedule_from_job(user, drive, job, None, None,
                                                record.get("target"))
            except _SaveRefused:
                out.append((_schedule_view(record), "output_unavailable"))
                continue
            now = time.time()
            updated = dict(record, **fields)
            first = recurrence.next_due(record["recurrence"], now, BOX_TZ)
            updated.update(state=task_schedule.STATE_ACTIVE if first is not None
                           else task_schedule.STATE_ENDED, activated=now, next_due=first,
                           runs=0)
            if first is None:
                updated["ended_reason"] = recurrence.ended_reason(record["recurrence"], 0)
            if not self._schedule_in_scope(user, drive, updated):
                out.append((_schedule_view(record), "out_of_scope"))
                continue
            if not _log_query(user, drive, scope.rebuild(drive, updated["request"].get(
                    "scope_drives")), "task:schedule:update",
                    updated["request"].get("purpose") or {}, updated["request"].get("query") or "",
                    {"ok": True, "schedule_id": record["schedule_id"], "job_id": job["job_id"],
                     "state": task_schedule.STATE_ACTIVE, "activated": True},
                    access=self._access()):
                out.append((_schedule_view(record), "query log unavailable"))
                continue
            changes = {key: value for key, value in updated.items()
                       if key not in ("user", "drive", "schedule_id")}
            record = SCHEDULES.update(user, drive, record["schedule_id"], **changes)
            sys.stderr.write("[adapter] schedule %s of %s switched on: task %s approved\n"
                             % (record["schedule_id"], user, job["job_id"]))
            out.append((_schedule_view(record), None))
        return out

    def _schedule_list(self):
        """The caller's schedules; `supported` tells the UI whether it may offer
        scheduling at all (and why not)."""
        vvs = self._read_vvs()
        if vvs is None or (not _matrix_schedule_on() and self._task_guard()):
            return
        user, drive = vvs
        body = {"ok": True, "supported": True, "reason": None, "timezone": BOX_TZ_NAME,
                "max_per_user": SCHEDULE["max_per_user"],
                "catchup_hours": SCHEDULE["catchup_hours"], "schedules": [],
                "kind": MATRIX_KIND if _matrix_schedule_on() else "office",
                "case_runs": _schedule_case_offered(),
                "formats": list(MATRIX_FORMATS) if _matrix_schedule_on() else None,
                "name_tokens": schedule_output.TOKEN_HELP}
        if not _schedule_on():
            body.update(supported=False, reason="off")
        elif _matrix_schedule_on() and not _matrix_caller_ok(getattr(self, "_caller", None)):
            body.update(supported=False, reason="no_principal")
        elif not _matrix_schedule_on() and \
                not _schedule_caller_ok(getattr(self, "_caller", None)):
            body.update(supported=False, reason="web_account")
        body["schedules"] = [_schedule_view(record) for record in SCHEDULES.list(user, drive)]
        self._send(200, body)

    def _schedule_record(self, payload):
        """(user, drive, record) of the caller's schedule, or None after the refusal;
        another user's or another drive's schedule does not exist for the caller."""
        if self._locked_guard():
            return None
        vvs = self._schedule_guard()
        if vvs is None:
            return None
        user, drive = vvs
        record = SCHEDULES.get(user, drive, str(payload.get("schedule_id") or ""))
        if record is None:
            self._send(404, {"ok": False, "error": "unknown schedule_id"})
            return None
        return user, drive, record

    def _schedule_update(self):
        """Change a schedule: pause or resume it (`state`), its rule (`recurrence`),
        its output (`output`, `format`) or its target (`target`, a drive the caller
        is granted now). Resuming checks its drives against the caller's scope now;
        a resumed schedule or a new rule takes the next deadline from now. A
        schedule waiting for its first result's approval cannot be resumed."""
        payload = self._read_json()
        found = self._schedule_record(payload)
        if found is None:
            return
        user, drive, record = found
        changes, summary = {}, {}
        awaiting = record.get("state") == task_schedule.STATE_AWAITING
        ended = record.get("state") == task_schedule.STATE_ENDED
        if "state" in payload:
            state = str(payload.get("state") or "").strip().lower()
            if state not in (task_schedule.STATE_ACTIVE, task_schedule.STATE_PAUSED):
                self._send(400, {"ok": False, "error": "invalid_state"})
                return
            if awaiting:
                self._send(409, {"ok": False, "error": "awaiting_approval"})
                return
            if state == task_schedule.STATE_ACTIVE and ended and payload.get(
                    "recurrence") is None:
                # nothing to resume: its rule has no run left (a new rule revives it)
                self._send(409, {"ok": False, "error": "ended",
                                 "reason": record.get("ended_reason")})
                return
            if state == task_schedule.STATE_ACTIVE and \
                    record.get("state") == task_schedule.STATE_PAUSED and \
                    record.get("paused_reason") == "admin":
                # an administrator's pause holds until an administrator resumes it
                self._send(403, {"ok": False, "error": "paused_by_admin"})
                return
            changes["state"] = summary["state"] = state
            if state == task_schedule.STATE_PAUSED:
                changes["paused_reason"] = "user"
            elif record.get("state") != task_schedule.STATE_ACTIVE:
                changes.update(paused_reason=None, retry_reason=None, retry_at=None)
        if payload.get("recurrence") is not None:
            try:
                rule, _ = _schedule_rule(payload.get("recurrence"))
            except recurrence.RuleError as e:
                self._send(400, {"ok": False, "error": "invalid_recurrence", "field": e.code,
                                 "message": str(e)})
                return
            if rule != record.get("recurrence"):
                # a new rule starts its count again, and revives an ended schedule
                changes.update(recurrence=rule, retry_reason=None, retry_at=None, runs=0,
                               ended_reason=None, ended_at=None)
                if ended and changes.get("state") != task_schedule.STATE_PAUSED:
                    changes["state"] = task_schedule.STATE_ACTIVE
                summary["recurrence"] = rule
        if _is_matrix_schedule(record) and (payload.get("output") or payload.get("format")):
            fmt = str(payload.get("format") or record.get("format") or "docx").strip().lower()
            if fmt not in MATRIX_FORMATS:
                self._send(400, {"ok": False, "error": "unsupported format: %s" % fmt,
                                 "field": "format", "formats": list(MATRIX_FORMATS)})
                return
            changes["format"] = summary["format"] = fmt
        elif payload.get("output") or payload.get("format"):
            output, fmt = self._schedule_output(user, drive, record, payload)
            if output is None:
                return
            changes.update(output=output, format=fmt)
            summary.update(output=output, format=fmt)
        if payload.get("target"):
            changes["target"] = summary["target"] = corpus.norm(str(payload["target"]))
            if _is_matrix_schedule(record) and not _store_holds(changes["target"]):
                self._send(400, {"ok": False, "error": "target_unsupported", "field": "target"})
                return
        extras = self._schedule_extras(payload, changes.get("target") or record.get("target"),
                                       record)
        if extras is None:
            return
        changes.update(extras)
        summary.update(extras)
        if not changes:
            self._send(400, {"ok": False, "error": "empty", "message": "nothing to change"})
            return
        updated = dict(record, **changes)
        resumed = changes.get("state") == task_schedule.STATE_ACTIVE and \
            record.get("state") != task_schedule.STATE_ACTIVE
        if not awaiting and (resumed or "recurrence" in changes):
            changes["next_due"] = recurrence.next_due(updated["recurrence"], time.time(),
                                                      BOX_TZ, runs=int(updated.get("runs") or 0))
        if resumed and not self._schedule_in_scope(user, drive, updated) or (
                "target" in changes and not _resolve_scope(
                    self.headers, user, drive, self._caller).contains_root(changes["target"])):
            self._send(403, {"ok": False, "error": "out_of_scope",
                             "message": "a drive of the task or the target is not in your "
                                        "scope"})
            return
        if not self._schedule_logged(user, drive, record, "task:schedule:update",
                                     (record.get("request") or {}).get("purpose") or {},
                                     summary):
            return
        record = SCHEDULES.update(user, drive, record["schedule_id"], **changes)
        self._send(200, {"ok": True, "schedule": _schedule_view(record)})

    def _schedule_output(self, user, drive, record, payload):
        """(output, format) of a changed schedule, checked against its task when it is
        still kept; (None, None) after the refusal."""
        output = str(payload.get("output") or record.get("output") or "").strip().lower()
        fmt = str(payload.get("format") or "").strip().lower() or None
        try:
            job = JOBS.get(user, drive, record.get("job_id")) if record.get("job_id") else None
        except ValueError:
            job = None
        if record.get("state") == task_schedule.STATE_AWAITING or job is None or \
                not job.get("result"):
            # no result to check against (yet): the filled sample is tried at each
            # run, the own report in its format
            if output not in (office_task.OUTPUT_TEMPLATE, office_task.OUTPUT_REPORT) or (
                    output == office_task.OUTPUT_REPORT
                    and (fmt or "docx") not in office_task.FORMATS):
                self._send(400, {"ok": False, "error": "unsupported format: %s"
                                 % (fmt or output)})
                return None, None
            return output, (fmt or "docx") if output == office_task.OUTPUT_REPORT else \
                record.get("format")
        try:
            output, fmt = _task_output_choice(job, output, fmt)
        except _SaveRefused as e:
            self._send(e.status, e.body)
            return None, None
        available = office_task.outputs(job)
        if available and output not in available:
            self._send(409, {"ok": False, "error": "output_unavailable", "output": output,
                             "outputs": available})
            return None, None
        return output, fmt

    def _schedule_run(self):
        """Run a schedule now: the same rules as a run on time (its scope computed
        again, only a complete result saved, a lost drive pauses it); its next
        deadline stays. 202 {job_id}; 409 `running` while its previous run goes on."""
        payload = self._read_json()
        found = self._schedule_record(payload)
        if found is None:
            return
        user, drive, record = found
        if record.get("state") == task_schedule.STATE_AWAITING:
            self._send(409, {"ok": False, "error": "awaiting_approval"})
            return
        if record.get("state") == task_schedule.STATE_PAUSED and \
                record.get("paused_reason") == "admin":
            self._send(403, {"ok": False, "error": "paused_by_admin"})
            return
        if not self._schedule_in_scope(user, drive, record):
            self._send(403, {"ok": False, "error": "out_of_scope",
                             "message": "a drive of the task or the target is not in your "
                                        "scope"})
            return
        if not self._schedule_logged(user, drive, record, "task:schedule:run",
                                     (record.get("request") or {}).get("purpose") or {}, {}):
            return
        answer = _schedule_runner().run_now(user, drive, record["schedule_id"])
        record = SCHEDULES.get(user, drive, record["schedule_id"]) or record
        view = _schedule_view(record)
        if answer is None:
            self._send(404, {"ok": False, "error": "unknown schedule_id"})
            return
        kind, value = answer
        if kind == task_schedule.LAUNCHED:
            sys.stderr.write("[adapter] schedule %s of %s: run now, %s queued\n"
                             % (record["schedule_id"], user, value))
            self._send(202, {"ok": True, "job_id": value, "schedule": view})
        elif kind == task_schedule.OVERLAP:
            self._send(409, {"ok": False, "error": "running", "job_id": value,
                             "schedule": view})
        elif kind == task_schedule.PAUSE:
            self._send(403, {"ok": False, "error": value, "paused": True, "schedule": view})
        elif value == task_schedule.QUEUE_FULL:
            self._send(429, {"ok": False, "error": "queue_full", "schedule": view})
        elif value == task_schedule.SHUTTING_DOWN:
            self._send(409, {"ok": False, "error": "box_shutting_down", "schedule": view})
        else:
            self._send(503, {"ok": False, "error": value or "source_unavailable",
                             "schedule": view})

    def _schedule_preview(self):
        """The request the next run asks, its periods moved to that run's day, and
        when it is ready and starts: for a task (`job_id`), a schedule
        (`schedule_id`) or a proposal (`proposal_id`), by `recurrence` (default:
        the schedule's own)."""
        payload = self._read_json()
        if payload.get("schedule_id"):
            found = self._schedule_record(payload)
            if found is None:
                return
            user, drive, record = found
        elif payload.get("job_id") and _matrix_schedule_on():
            vvs = self._schedule_guard()
            if vvs is None:
                return
            user, drive = vvs
            try:
                job = JOBS.get(user, drive, str(payload.get("job_id")))
            except ValueError:
                job = None
            template = _matrix_template(job) if job else None
            if template is None:
                self._send(404 if job is None else 409,
                           {"ok": False, "error": "unknown job_id" if job is None
                            else "not_schedulable"})
                return
            record = {"request": template, "template_created": job.get("created"),
                      "created": time.time(),
                      "template_seconds": max(0.0, float(job.get("finished") or 0)
                                              - float(job.get("started") or 0))}
        elif payload.get("job_id"):
            found = self._task_job(payload)
            if found is None or self._schedule_refused():
                return
            user, drive, job = found
            record = {"request": {"query": _schedule_query(user, drive, job),
                                  "answered": (job.get("request") or {}).get("answered") or [],
                                  "params": (job.get("request") or {}).get("params") or {}},
                      "template_created": job.get("created"), "created": time.time(),
                      "template_seconds": max(0.0, float(job.get("finished") or 0)
                                              - float(job.get("started") or 0))}
        elif payload.get("proposal_id"):
            found = self._proposal_of(payload)
            if found is None or self._schedule_refused():
                return
            record = {"request": {"query": found[2].get("query") or ""},
                      "created": time.time()}
        elif payload.get("recurrence") is not None:
            # a rule alone: the dates of its next runs (the dialog before any task exists)
            if self._locked_guard() or self._schedule_guard() is None:
                return
            record = None
        else:
            self._send(400, {"ok": False, "error": "Missing 'job_id'"})
            return
        rule = record.get("recurrence") if record else None
        runs_done = int(record.get("runs") or 0) if record else 0
        if payload.get("recurrence") is not None:
            try:
                parsed = recurrence.parse(payload.get("recurrence"))
            except recurrence.RuleError as e:
                self._send(400, {"ok": False, "error": "invalid_recurrence", "field": e.code,
                                 "message": str(e)})
                return
            if parsed != rule:
                rule, runs_done = parsed, 0
        if not rule:
            self._send(400, {"ok": False, "error": "invalid_recurrence", "field": "freq"})
            return
        runs = recurrence.preview(rule, time.time(), BOX_TZ, n=PREVIEW_RUNS, runs=runs_done)
        body = _schedule_preview(record, runs[0]["due"]) if record and runs \
            else {"ok": True, "timezone": BOX_TZ_NAME}
        body.update(recurrence=rule, runs=runs)
        if payload.get("name_template"):
            # the dialog's preview of the first run's file name (the next case number
            # stands for the case: none is taken)
            try:
                template = schedule_output.clean_template(payload.get("name_template"))
            except schedule_output.OutputError as e:
                body["name_error"] = {"code": e.code, "message": str(e)}
            else:
                due = runs[0]["due"] if runs else time.time()
                ext = "." + str(payload.get("format") or "docx").strip().lower()[:5]
                body["name_preview"] = schedule_output.render_name(
                    template, ext, datetime.datetime.fromtimestamp(due, BOX_TZ),
                    (record or {}).get("case_ref") or _purpose().get("example"),
                    (record or {}).get("title") or ((record or {}).get("request") or {}).get(
                        "query"))
        self._send(200, body)

    def _schedule_delete(self):
        """Delete a schedule; a run already queued goes on as an ordinary task, its
        result is not saved without approval."""
        payload = self._read_json()
        found = self._schedule_record(payload)
        if found is None:
            return
        user, drive, record = found
        if not self._schedule_logged(user, drive, record, "task:schedule:delete",
                                     (record.get("request") or {}).get("purpose") or {}, {}):
            return
        SCHEDULES.delete(user, drive, record["schedule_id"])
        self._send(200, {"ok": True, "schedule_id": record["schedule_id"], "deleted": True})

    def _client_log(self):
        """The UI's own diagnostics (client_log.py): one bounded log line."""
        vvs = self._read_vvs(need_drive=False)
        if vvs is None:
            return
        entry = client_log.clean(self._read_json())
        if entry is None:
            self._send(400, {"ok": False, "error": "unknown client log"})
            return
        sys.stderr.write(client_log.line(vvs[0], entry))
        self._send(200, {"ok": True})

    def _feedback(self):
        """Rate one generated answer (up/down + optional reason/comment).
        The stored JSONL record carries the server-side answer trace joined by
        the audit id, so rated exchanges can be curated into a gold set."""
        if self._locked_guard():
            return
        vvs = self._read_vvs()
        if vvs is None:
            return
        user, drive = vvs
        payload = self._read_json()
        audit_id = str(payload.get("audit_id") or "").strip()
        rating = str(payload.get("rating") or "").strip().lower()
        if not audit_id:
            self._send(400, {"ok": False, "error": "Missing 'audit_id'"})
            return
        if rating not in feedback.RATINGS:
            self._send(400, {"ok": False,
                             "error": "rating must be one of %s"
                                      % (feedback.RATINGS,)})
            return
        trace = TRACES.get(audit_id)
        entry = {"ts": time.time(), "user": user, "drive": corpus.norm(drive),
                 "audit_id": audit_id, "rating": rating,
                 "reason": str(payload.get("reason") or "").strip()[:64] or None,
                 "comment": str(payload.get("comment") or "").strip()[:2000] or None,
                 "trace": trace}
        if trace is None:
            # Evicted/restarted: keep the client's echo so the rating still
            # points at SOME record of the exchange.
            entry["client"] = {
                "question": str(payload.get("question") or "")[:2000],
                "answer": str(payload.get("answer") or "")[:8000]}
        try:
            stored = FEEDBACK.record(entry)
        except OSError as e:
            self._send(500, {"ok": False,
                             "error": "feedback store unavailable: %s" % e})
            return
        self._send(200, {"ok": True, "stored": stored,
                         "trace": trace is not None})

    def _files_list(self):
        vvs = self._read_vvs()
        if vvs is None:
            return
        user, drive = vvs
        self._send(200, {"ok": True, "files": FILES.list(user, drive),
                         "download_path": FILES_DOWNLOAD_PATH})

    def _scope_info(self):
        """The drives this caller may search. The UI cannot work this out on
        its own: the entitlement never passes through the browser."""
        vvs = self._read_vvs()
        if vvs is None:
            return
        user, drive = vvs
        try:
            resolved = _resolve_scope(self.headers, user, drive, self._caller)
        except ValueError as e:
            self._send(400, {"ok": False, "error": str(e)})
            return
        visible = _visible(self._access())
        roots = [root for root in resolved.drive_roots
                 if root == resolved.active_root or visible(root)]
        self._send(200, {
            "ok": True,
            "active_drive": resolved.active_root,
            "source": resolved.source,
            # The box named no drive: the user may pick the active one among
            # the drives below (POST /ui/scope/active); `chosen` once it did.
            "choosable": self._drive_promoted,
            "chosen": self._drive_chosen,
            # A room the ACL hides is not offered; the active drive always is,
            # it is where the ViVeSecBox put the user.
            "drives": [{"path": root,
                        "name": root.rsplit("/", 1)[-1],
                        "active": root == resolved.active_root}
                       for root in roots],
            # The caller's last "Search in" choice (POST /ui/scope/search) within
            # the drives above; null: none (the active drive alone).
            "search": drive_choice.visible(
                SCOPE_CHOICES.get(drive_choice.key_of(self._caller)), roots),
            # AC9: a folder or file whose name starts with one of these is left
            # out of the search (source_exclude); the file panel marks them.
            "exclude_markers": list(source_exclude.MARKERS)})

    def _scope_search(self):
        """{mode: active|all|pick, drives}: the caller's "Search in" choice, kept
        per user (R-K5, R-A2). A preference, never a grant: a pick may only name
        drives the scope info offers this caller now (else 403), and every
        request is still narrowed and checked on its own."""
        vvs = self._read_vvs()
        if vvs is None:
            return
        user, drive = vvs
        payload = self._read_json()
        try:
            choice = drive_choice.clean_scope(payload if isinstance(payload, dict) else None)
            resolved = _resolve_scope(self.headers, user, drive, self._caller)
        except ValueError as e:
            self._send(400, {"ok": False, "error": "invalid_scope", "message": str(e)[:200]})
            return
        visible = _visible(self._access())
        roots = [root for root in resolved.drive_roots
                 if root == resolved.active_root or visible(root)]
        kept = drive_choice.visible(choice, roots)
        if choice["mode"] == "pick" and (kept is None or len(kept["drives"]) != len(
                choice["drives"])):
            self._send(403, {"ok": False, "error": "drive outside the request scope"})
            return
        SCOPE_CHOICES.set(drive_choice.key_of(self._caller),
                          None if choice["mode"] == "active" else kept)
        self._send(200, {"ok": True, "search": None if choice["mode"] == "active" else kept})

    def _scope_active(self):
        """The user picks the active drive when the box named none (R-K5).
        Only one of the drives granted to this request (and not hidden by the
        ACL) is accepted; an empty `drive` forgets the choice. A request whose
        drive the box named cannot be moved: 409 drive_fixed."""
        vvs = self._read_vvs()
        if vvs is None:
            return
        payload = self._read_json()
        if not self._drive_promoted:
            self._send(409, {"ok": False, "error": "drive_fixed"})
            return
        key = drive_choice.key_of(self._caller)
        wanted = str(payload.get("drive") or "").strip()
        if not wanted:
            DRIVE_CHOICES.set(key, None)
            active = self._drive_granted[0]
        else:
            active = drive_choice.pick(self._drive_granted, wanted)
            if active is None or not _visible(self._access())(active):
                self._send(403, {"ok": False, "error": "drive outside the request scope: %s"
                                                       % wanted})
                return
            DRIVE_CHOICES.set(key, active)
        self._send(200, {"ok": True, "active_drive": corpus.norm(active),
                         "chosen": bool(wanted)})

    def _ui_children(self):
        """Folder listing for the UI (E03). Unlike the /index/get/children
        sync read it checks the identity, the drive scope and the ACL; a folder
        the caller may not see answers exactly like a missing one."""
        if APP_MODE == APP_ANALYST:
            self._send(403, {"ok": False, "error": "folder browsing is not available on this box"})
            return
        vvs = self._read_vvs()
        if vvs is None:
            return
        user, drive = vvs
        payload = self._read_json()
        req_scope = _resolve_scope(self.headers, user, drive, self._caller)
        raw = str(payload.get("path") or "").strip()
        path = corpus.norm(raw) if raw else req_scope.active_root
        if not req_scope.contains_path(path):
            self._send(403, {"ok": False, "error": "path outside the request scope"})
            return
        visible = _visible(self._access())
        if not visible(path):
            self._send(404, {"ok": False, "error": "not-found"})
            return
        entries = MIRROR.get_children(path, visible=visible)
        entries.sort(key=lambda entry: (bool(entry.get("file")), entry.get("path") or ""))
        self._send(200, {"ok": True, "path": path, "entries": entries})

    def _ui_insight(self):
        """The system view of ONE caller: drive, file and index counts over
        what this caller may see (E03). Operational values without document
        content (features, watchdog, storage mode) are box-wide."""
        vvs = self._read_vvs()
        if vvs is None:
            return
        user, drive = vvs
        req_scope = _resolve_scope(self.headers, user, drive, self._caller)
        access = self._access()
        visible = _visible(access)
        drives, types = [], {}
        totals = {"files": 0, "folders": 0, "bytes": 0}
        truncated = False
        corpus_ids = []
        for root, corpus_id in zip(req_scope.drive_roots, req_scope.corpus_ids):
            if root != req_scope.active_root and not visible(root):
                continue
            corpus_ids.append(corpus_id)
            entries = MIRROR.find(root, "", files_only=False,
                                  limit=INSIGHT_SCAN_LIMIT, visible=visible)
            truncated = truncated or len(entries) >= INSIGHT_SCAN_LIMIT
            row = {"path": root, "name": root.rsplit("/", 1)[-1],
                   "files": 0, "folders": 0, "bytes": 0}
            for entry in entries:
                if not entry.get("file"):
                    row["folders"] += 1
                    continue
                size = entry.get("size") or 0
                row["files"] += 1
                row["bytes"] += size
                name = (entry.get("path") or "").rsplit("/", 1)[-1]
                ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
                key = ext if ext and len(ext) <= 5 else "other"
                bucket = types.setdefault(key, {"ext": key, "files": 0, "bytes": 0})
                bucket["files"] += 1
                bucket["bytes"] += size
            for key in totals:
                totals[key] += row[key]
            drives.append(row)
        index = None
        try:
            index = rag_post_json("/rag/scope_stats", {
                "corpus_ids": corpus_ids, "tenant_id": TENANT_ID,
                "access": access.as_rag()}).get("stats")
        except Exception as e:  # noqa: BLE001
            sys.stderr.write("[adapter] insight: scope stats unavailable: %s\n" % e)
        self._send(200, {
            "ok": True, "drives": drives, "truncated": truncated,
            "types": sorted(types.values(), key=lambda t: -t["files"]),
            "index": index, "generated_files": len(FILES.list(user, drive)),
            "storage_mode": STORAGE.status().get("mode"),
            "ws_fs": {"connected": WSFS.connected()},
            "features": FEATURES, "watchdog_seconds": WATCHDOG_SECONDS,
            "sessions": {"active": SESSIONS.stats().get("active")},
            **totals})

    # -- unreadable documents (E10b) --------------------------------------------
    def _is_leader(self):
        """A leader sees everyone's query log: named in ADAPTER_LEADERS, or holding
        a role of ADAPTER_LEADER_ROLES from a directory lookup without error
        (an unknown membership is no role, as in acl.py)."""
        caller = getattr(self, "_caller", None)
        if caller is None:
            return False
        if (caller.user or "").casefold() in LEADERS:
            return True
        if not LEADER_ROLES:
            return False
        info = _directory_info(caller)
        if info is None or info.error is not None or info.source == "off":
            return False
        return any(str(role).casefold() in LEADER_ROLES for role in info.roles)

    def _ui_querylog(self):
        """The query log as its viewer may see it: an analyst their own records,
        a leader everyone's. A cited document the viewer may not see now is
        counted, not named. Viewing is itself logged (`querylog:view`)."""
        if self._locked_guard():
            return
        vvs = self._read_vvs()
        if vvs is None:
            return
        user, drive = vvs
        payload = self._read_json()
        req_scope = self._scope_for(user, drive, payload)
        if req_scope is None:
            return
        leader = self._is_leader()
        if not leader and not (user or "").strip():
            # Without a name an analyst's filter would be no filter: fail closed.
            self._send(403, {"ok": False, "error": "the query log needs a known user"})
            return
        try:
            since, until = querylog.view_range(payload.get("from"), payload.get("to"))
        except ValueError as e:
            self._send(400, {"ok": False, "error": "from/to: %s" % e})
            return
        wanted = " ".join(str(payload.get("user") or "").split())[:200] if leader else user
        case_ref = " ".join(str(payload.get("case_ref") or "").split())[:purpose.MAX_CASE_REF]
        offset, limit = _review_int(payload, "offset", 0), _review_int(payload, "limit", 50)
        before = payload.get("before")
        before = before if isinstance(before, str) and re.fullmatch(r"\d{8}:\d+", before) \
            else None
        out = {"records": [], "total": 0, "as_of": before or "00000000:0"}
        if QUERY_LOG.enabled:
            out = QUERY_LOG.read(since, until, wanted or None, case_ref or None, offset,
                                 limit or 50, before=before,
                                 exact=payload.get("case_ref_exact") is True)
        visible = _visible(self._access())
        # E29: a protected member's records and the protected records they read are
        # shown to anyone else only by fingerprint (question_sha256) and counts.
        member = _protected_member(self._access()) is True
        for record in out["records"]:
            result = record.get("result")
            sealed = bool(record.get("protected")) and not member
            if sealed:
                record.pop("question", None)
                record["sealed"] = True
            if isinstance(result, dict) and isinstance(result.get("sources"), list):
                cited = result["sources"]
                result["sources"] = [] if sealed else [
                    p for p in cited if isinstance(p, str) and req_scope.contains_path(p)
                    and visible(p) and (member or not _protected_path(p))]
                result["hidden_sources"] = len(cited) - len(result["sources"])
        view = {"from": since.isoformat(), "to": until.isoformat(), "user": wanted or None,
                "case_ref": case_ref or None, "offset": offset}
        if case_ref and payload.get("case_ref_exact") is True:
            view["case_ref_exact"] = True
        if not _log_query(user, drive, req_scope, "querylog:view", {},
                          json.dumps(view, ensure_ascii=False, sort_keys=True),
                          {"ok": True, "records": len(out["records"]),
                           "total": out["total"], "leader": leader}, access=self._access()):
            self._send(503, {"ok": False, "error": "query log unavailable"})
            return
        self._send(200, {"ok": True, "enabled": _purpose()["mode"] != "off" and QUERY_LOG.enabled,
                         "role": "leader" if leader else "analyst",
                         "retention_days": QUERY_LOG.retention_days,
                         "keeps_text": QUERY_LOG.keep_text, "from": view["from"],
                         "to": view["to"], "as_of": out["as_of"], "total": out["total"],
                         "records": out["records"]})

    def _skipped_docs(self, req_scope, access):
        res = rag_post_json("/index/skipped", {"corpus_ids": list(req_scope.corpus_ids),
                                               "access": access.as_rag()})
        visible = _visible(access)
        return [d for d in res.get("skipped") or []
                if req_scope.contains_path(d.get("source_path") or "")
                and visible(d.get("source_path") or "")]

    def _index_skipped(self):
        """The documents of the caller's own scope the search cannot read --
        scans waiting for OCR or interrupted, unsupported or empty files, pages
        OCR skipped -- with the reason. The RAG filters by scope and ACL in its
        query; the paths are checked here again, as for graph answers. On a
        standalone box a store writer may read them again (`can_reread`), and
        each listed document says how far its reread got."""
        if self._locked_guard():
            return
        vvs = self._read_vvs()
        if vvs is None:
            return
        user, drive = vvs
        payload = self._read_json()
        req_scope = self._scope_for(user, drive, payload)
        if req_scope is None:
            return
        access = self._access()
        docs = self._skipped_docs(req_scope, access)
        reasons = {}
        for d in docs:
            reasons[d.get("reason") or "unknown"] = reasons.get(d.get("reason") or "unknown", 0) + 1
        limit = max(1, min(int(payload.get("limit") or SKIPPED_LIST_LIMIT), SKIPPED_LIST_LIMIT))
        writer = _rereadable() and self._store_writer()
        listed = []
        for d in docs[:limit]:
            item = {k: d.get(k) for k in ("source_path", "reason", "ocr_state", "skipped_pages",
                                          "size") if d.get(k) is not None}
            state = REREAD.status(d.get("source_path") or "") if writer else None
            if state:
                item["reread"] = {"state": state["state"], "error": state.get("error")}
            if writer:
                # Only a file the box holds can be read again; one indexed by an
                # earlier sync is listed (and may be deleted) but not reread.
                try:
                    item["stored"] = STORE.kind(STORE.canonical(d.get("source_path") or "")) \
                        == "file"
                except drivestore.StoreError:
                    item["stored"] = False
            listed.append(item)
        self._send(200, {"ok": True, "count": len(docs), "reasons": reasons,
                         "pages_skipped": sum(len(d.get("skipped_pages") or []) for d in docs),
                         "documents": listed, "truncated": len(docs) > limit,
                         "can_reread": writer, "can_delete": writer,
                         "rereading": REREAD.pending() if writer else 0})

    def _index_reread(self):
        """A store writer of a standalone box sends unreadable stored documents
        through extraction (OCR included) again: the listed `paths`, or every
        document of the scope the search skipped for `reason`. Only files the
        box holds, inside the scope and visible to the caller, are queued."""
        if not _rereadable():
            self._send(404, {"ok": False, "error": "not available in this mode"})
            return
        ctx = self._store_context(write=True)
        if ctx is None:
            return
        payload = self._read_json()
        req_scope, visible = ctx["scope"], ctx["visible"]
        if isinstance(payload.get("paths"), list):
            wanted = [str(p) for p in payload["paths"][:REREAD_MAX_PATHS] if p]
        elif payload.get("reason"):
            reason = str(payload["reason"])
            wanted = [d["source_path"] for d in self._skipped_docs(req_scope, ctx["access"])
                      if d.get("reason") == reason][:REREAD_MAX_PATHS]
        else:
            self._send(400, {"ok": False, "error": "paths or reason required"})
            return
        paths, skipped = [], []
        for raw in wanted:
            try:
                path = STORE.canonical(raw)
            except drivestore.StoreError:
                skipped.append(raw)
                continue
            if not req_scope.contains_path(path) or not visible(path) \
                    or STORE.kind(path) != "file":
                skipped.append(raw)
                continue
            paths.append(path)
        queued, refused = REREAD.submit(paths)
        if queued:
            STORE.event("reread", ctx["user"], queued[0], entries=len(queued))
        self._send(200, {"ok": True, "queued": len(queued), "skipped": len(skipped),
                         "refused": len(refused)})

    # -- relationship analysis (E26) ------------------------------------------
    def _graph_request(self, bound=False):
        """(user, payload, scope, access, scope body) of a graph call, or None
        after the refusal. The scope body is what the graph filters on; the
        client can narrow the drives (`drives`) but never send its own. A
        `bound` call (one that reveals content) must carry its purpose, kept in
        self._bound for the query log."""
        if self._locked_guard():
            return None
        vvs = self._read_vvs()
        if vvs is None:
            return None
        user, drive = vvs
        payload = self._read_json()
        req_scope = self._scope_for(user, drive, payload)
        if req_scope is None:
            return None
        self._bound = {}
        if bound:
            self._bound = self._purpose_for(payload)
            if self._bound is None:
                return None
            self._bound_drive = drive
        access = self._access()
        return (user, payload, req_scope, access,
                {"corpus_ids": list(req_scope.corpus_ids), "access": access.as_rag()})

    # -- typical questions of a fresh chat (E33, starters.py) -----------------
    def _ui_starters(self):
        """The name of the relationship view and the typical questions, from the
        domain profile in the user's language (`lang`). A question is offered
        only when the relation types it needs have data in the caller's own
        scope, counted per request (never cached); a failed count offers none of
        them. Without a graph: the general document questions."""
        if self._locked_guard():
            return
        vvs = self._read_vvs()
        if vvs is None:
            return
        user, drive = vvs
        WARMUP.nudge()
        payload = self._read_json()
        req_scope = self._scope_for(user, drive, payload)
        if req_scope is None:
            return
        code = starters.lang_code(payload.get("lang"), DEFAULT_LANG_CODE)
        prof, present, counts, subjects = None, set(), {}, {}
        if GRAPH.enabled:
            access = self._access()
            scope_body = {"corpus_ids": list(req_scope.corpus_ids), "access": access.as_rag()}
            try:
                # The profile is box-wide (cached briefly); the caller's view of it is not.
                prof = orchestrator.for_caller(orchestrator.profile(GRAPH), access.as_rag())
            except graph.GraphError as e:
                sys.stderr.write("[adapter] starters: graph profile unavailable: %s\n" % e)
            needs = sorted(starters.needed(prof))[:20]
            if prof and needs:
                try:
                    res = GRAPH.post("/query/aggregate", dict(
                        scope_body, relations=needs, group_by="relation", limit=len(needs)),
                        timeout=STARTERS_TIMEOUT)
                    counts = {row.get("key"): row.get("count") or 0
                              for row in res.get("rows") or [] if (row.get("count") or 0) > 0}
                    present = set(counts)
                except graph.GraphError as e:
                    sys.stderr.write("[adapter] starters: relation count failed: %s\n" % e)
            if prof:
                # E34: a starting entity for the questions that name a kind, from the
                # caller's own scope, looked up now and never kept.
                check = _visible(access)
                visible = lambda path: req_scope.contains_path(path) and check(path)  # noqa: E731
                for ids, body in starters.subject_queries(
                        prof, starters.shown(prof, present)[:starters.MAX_STARTERS]):
                    try:
                        res = GRAPH.post("/query/aggregate", dict(scope_body, **body),
                                         timeout=STARTERS_TIMEOUT)
                    except graph.GraphError as e:
                        sys.stderr.write("[adapter] starters: subject lookup failed: %s\n" % e)
                        continue
                    label = starters.pick_subject(res, visible)
                    if label:
                        subjects.update((i, label) for i in ids)
        out = dict(starters.build(prof, code, present, counts, subjects), ok=True, lang=code,
                   graph=GRAPH.enabled, doc_questions=self._doc_questions_offered(req_scope, code))
        # B4: a yes/no only -- no source, group or record is named.
        out["records_restricted"] = bool(prof) and record_access.restricted(
            prof, self._access().as_rag())
        self._send(200, out)

    def _doc_questions_offered(self, req_scope, code):
        """E34 F3b: the questions generated from the documents of the scope's
        drives, each only while every document it was drawn from is indexed and
        visible to this caller now. A drive never generated is queued (once it is
        quiet), so a box that had documents before gets them too."""
        if not DOC_QUESTIONS_SETTINGS["enabled"]:
            return []
        records = []
        for root in req_scope.drive_roots:
            record = DOC_QUESTIONS.get(root)
            if record is None:
                if MIRROR.find(root, "", files_only=True, limit=1):
                    DOC_QUESTIONS_DUE.touch(root, renew=False)
                continue
            records.append(record)
        if not records:
            return []
        check = _visible(self._access())

        def ok(path):
            return ("/~protected/" not in path and req_scope.contains_path(path)
                    and MIRROR.get(path) is not None and check(path))
        return doc_questions.offered(records, code, ok)

    def _graph_post(self, path, body):
        """The graph's answer, or None after relaying its error."""
        try:
            return GRAPH.post(path, body)
        except graph.GraphError as e:
            self._send(e.status, e.body)
            return None

    def _is_graph_admin(self, user):
        """Named in ADAPTER_GRAPH_ADMINS, or, on a standalone box or with the
        rights of a local account (_local_rights), a caller whose account holds
        the admin role (a ViVeSecBox user signed in through the tunnel has a
        generated name that no list can name in advance)."""
        if (user or "").casefold() in GRAPH_ADMINS:
            return True
        return ((INTEGRATION == integration.MODE_STANDALONE or self._local_rights())
                and ADMIN_PRINCIPAL in self._app_access().principals)

    def _graph_admin(self, user):
        if self._is_graph_admin(user):
            return True
        self._send(403, {"ok": False, "error": "changing the shared graph is not allowed"})
        return False

    def _can_import(self, user):
        """A graph administrator, or a caller holding a role of
        ADAPTER_GRAPH_IMPORT_ROLES from a directory lookup without error (an
        unknown membership is no role, as in acl.py)."""
        if self._is_graph_admin(user):
            return True
        caller = getattr(self, "_caller", None)
        if caller is None or not GRAPH_IMPORT_ROLES:
            return False
        info = _directory_info(caller)
        if info is None or info.error is not None or info.source == "off":
            return False
        return any(str(role).casefold() in GRAPH_IMPORT_ROLES for role in info.roles)

    def _import_admin(self, user):
        if self._can_import(user):
            return True
        self._send(403, {"ok": False, "error": "loading structured data is not allowed"})
        return False

    def _graph_query(self):
        ctx = self._graph_request(bound=True)
        if ctx is None:
            return
        _, payload, req_scope, access, scope_body = ctx
        name = str(payload.get("query") or "")
        params = payload.get("params") or {}
        if name not in graph.QUERIES or not isinstance(params, dict):
            self._send(400, {"ok": False, "error": "query must be one of %s with object params"
                                                   % sorted(graph.QUERIES)})
            return
        params = dict(params)
        compact = params.pop("compact", None) is True and name == "neighborhood"
        res = self._graph_post("/query/" + name, dict(params, **scope_body))
        if res is None or not self._graph_cites_visible(res, req_scope, access):
            return
        if not self._log_graph(ctx, "graph:" + name, json.dumps(params, sort_keys=True),
                               [d.get("source_path") for d in (res.get("documents") or {}).values()]):
            return
        self._send(200, graph.compact_picture(res) if compact else res)

    def _graph_cites_visible(self, res, req_scope, access):
        """Second line of defence, as for RAG contexts: the graph's copy of the
        ACL can lag the mirror. A cited document the policy hides fails the call
        (False after the refusal)."""
        visible = _visible(access)
        for doc in (res.get("documents") or {}).values():
            source = doc.get("source_path") or ""
            if not req_scope.contains_path(source) or not visible(source):
                _acl_resync_needed()
                sys.stderr.write("[adapter] graph: answer cited a hidden document (stale ACL)\n")
                self._send(503, {"ok": False, "error": "access rules are being synchronised, "
                                                       "retry shortly"})
                return False
        return True

    # -- watchlist pilot (watch.py) ------------------------------------------
    def _watch_request(self, bound=False):
        if not WATCHLIST:
            self._send(404, {"ok": False, "error": "the watchlist is not enabled"})
            return None
        return self._graph_request(bound=bound)

    def _watch_neighbourhood(self, ctx, entity_id):
        """The entity's one-hop relations in the caller's scope and access, or None
        after the refusal."""
        res = self._graph_post("/query/neighborhood", dict(ctx[4], id=entity_id, hops=1,
                                                           limit=watch.NEIGHBOURS))
        if res is None or not self._graph_cites_visible(res, ctx[2], ctx[3]):
            return None
        return res

    def _graph_watch_list(self):
        ctx = self._watch_request()
        if ctx is None:
            return
        items = WATCHES.list(ctx[0], ctx[2].session_scope)
        self._send(200, {"ok": True, "items": [WATCHES.public(i) for i in items],
                         "max_items": WATCHES.max_items, "max_days": WATCHES.max_days})

    def _graph_watch_add(self):
        ctx = self._watch_request(bound=True)
        if ctx is None:
            return
        user, payload, req_scope = ctx[0], ctx[1], ctx[2]
        entity_id = str(payload.get("entity_id") or "").strip()
        if not entity_id or len(entity_id) > 200:
            self._send(400, {"ok": False, "error": "entity_id is required"})
            return
        res = self._watch_neighbourhood(ctx, entity_id)
        if res is None:
            return
        node = next((n for n in res.get("nodes") or [] if n and n.get("id") == entity_id), None)
        if node is None:
            self._send(404, {"ok": False, "error": "not found"})
            return
        if len(WATCHES.list(user, req_scope.session_scope)) >= WATCHES.max_items and \
                WATCHES.get_entity(user, req_scope.session_scope, entity_id) is None:
            self._send(409, {"ok": False, "error": "at most %d watched entities"
                                                   % WATCHES.max_items})
            return
        if not self._log_graph(ctx, "watch:add", json.dumps({"entity": entity_id}), []):
            return
        try:
            item, created = WATCHES.add(user, req_scope.session_scope, node, res.get("edges"),
                                        self._bound.get("case_ref"), res.get("nodes") or [])
        except watch.WatchFull as e:
            self._send(409, {"ok": False, "error": str(e)})
            return
        self._send(200, {"ok": True, "created": created, "item": WATCHES.public(item)})

    def _graph_watch_remove(self):
        ctx = self._watch_request()
        if ctx is None:
            return
        removed = WATCHES.remove(ctx[0], ctx[2].session_scope, str(ctx[1].get("id") or ""))
        self._send(200, {"ok": True, "removed": removed})

    def _graph_watch_seen(self):
        ctx = self._watch_request()
        if ctx is None:
            return
        seen = WATCHES.seen(ctx[0], ctx[2].session_scope, str(ctx[1].get("id") or ""))
        self._send(200, {"ok": True, "seen": seen})

    def _graph_watch_check(self):
        """What is new about the caller's watched entities (or the given `ids`)
        since they last saw them: one graph call each, one query log record."""
        ctx = self._watch_request(bound=True)
        if ctx is None:
            return
        user, payload, req_scope = ctx[0], ctx[1], ctx[2]
        items = WATCHES.list(user, req_scope.session_scope)
        wanted = payload.get("ids")
        if isinstance(wanted, list) and wanted:
            wanted = {str(w) for w in wanted}
            items = [i for i in items if i["id"] in wanted]
        if not items:
            self._send(200, {"ok": True, "items": [], "documents": {}})
            return
        out, documents, found = [], {}, []
        for item in items:
            res = self._watch_neighbourhood(ctx, item["entity_id"])
            if res is None:
                return
            if not any(n and n.get("id") == item["entity_id"] for n in res.get("nodes") or []):
                # Not visible in this scope or access now (or merged away).
                out.append(dict(WATCHES.public(item), missing=True, new=[], more=[], gone=0))
                continue
            change = watch.diff(item, res)
            found.append((item["id"], change.pop("snapshot")))
            for row in change["new"] + change["more"]:
                for doc_id in row["doc_ids"]:
                    if doc_id in (res.get("documents") or {}):
                        documents[doc_id] = res["documents"][doc_id]
            out.append(dict(WATCHES.public(item), **change))
        question = json.dumps({"watch": [{"entity": i["entity_id"], "case_ref": i.get("case_ref")}
                                         for i in items]}, ensure_ascii=False, sort_keys=True)
        if not self._log_graph(ctx, "watch:check", question,
                               [d.get("source_path") for d in documents.values()]):
            return
        for watch_id, snap in found:
            WATCHES.checked(user, req_scope.session_scope, watch_id, snap)
        self._send(200, {"ok": True, "items": out, "documents": documents})

    def _log_graph(self, ctx, kind, question, sources):
        """Query log of a bound graph call; False after refusing it (log required
        and unwritable)."""
        if _log_query(ctx[0], self._bound_drive, ctx[2], kind, self._bound, question,
                      {"ok": True, "sources": querylog.sources_of(sources)}, access=ctx[3]):
            return True
        self._send(503, {"ok": False, "error": "query log unavailable"})
        return False

    def _graph_image_log(self):
        """A picture of the relationship view leaves the box (PNG or SVG, drawn in
        the browser): an export like the others, under the request's purpose and
        in the query log. The answer is the watermark -- who, for which case,
        when -- as the box knows it, not as the client claims it."""
        ctx = self._graph_request(bound=True)
        if ctx is None:
            return
        user, payload = ctx[0], ctx[1]
        fmt = str(payload.get("format") or "")
        if fmt not in ("png", "svg"):
            self._send(400, {"ok": False, "error": "format must be png or svg"})
            return
        shown = {"format": fmt, "view": "3d" if payload.get("view") == "3d" else "2d",
                 "nodes": _review_int(payload, "nodes", 0),
                 "edges": _review_int(payload, "edges", 0)}
        if not self._log_graph(ctx, "export:image", json.dumps(shown, sort_keys=True), []):
            return
        sys.stderr.write("[adapter] graph: picture export (%s, %d nodes) by %s\n"
                         % (fmt, shown["nodes"], user))
        self._send(200, {"ok": True, "user": user, "case_ref": self._bound.get("case_ref"),
                         "legal_basis": self._bound.get("legal_basis"),
                         "at": time.strftime("%Y-%m-%d %H:%M", time.localtime())})

    def _graph_status(self):
        """Processing progress over what this caller may see; queue sizes and
        totals are box-wide operational numbers without document names."""
        ctx = self._graph_request()
        if ctx is None:
            return
        _, _, req_scope, access, _ = ctx
        st = self._graph_post("/ingest/status", {})
        if st is None:
            return
        visible = _visible(access)

        def mine(path):
            return bool(path) and req_scope.contains_path(path) and visible(path)

        running = st.get("running") or None
        shown = None
        if running and mine(running.get("source_path")):
            shown = {k: running.get(k) for k in ("source_path", "started")}
        forward = GRAPH_FORWARD.stats()
        self._send(200, {
            "ok": True, "queued": st.get("queued", 0), "busy": running is not None,
            "running": shown,
            "totals": st.get("totals") or {},
            "recent": [r for r in st.get("recent") or [] if mine(r.get("source_path"))],
            "forward": {"pending": forward["pending"], "counts": forward["counts"]},
            "gpu": gpu_gate.GATE.stats()})

    def _graph_known_paths(self, user, scope_body, prefix, fresh, limit):
        """{(corpus_id, path)} of the documents the graph holds in this scope (and
        the /documents/profile answer); None after a refusal was sent. The list is
        reused per user and scope while the graph's document count stays the same
        (at most GRAPH_PATHS_TTL seconds)."""
        key = ((user or "").casefold(), tuple(sorted(scope_body.get("corpus_ids") or [])),
               prefix)
        body = dict(scope_body, path_prefix=prefix, limit=limit)
        cached = _GRAPH_PATHS.get(key)
        if not fresh and cached and time.time() - cached[0] < GRAPH_PATHS_TTL:
            res = self._graph_post("/documents/profile", body)
            if res is None:
                return None
            if sum((res.get("counts") or {}).values()) == cached[2]:
                return cached[1], res
        res = self._graph_post("/documents/profile", dict(body, with_paths=True))
        if res is None:
            return None
        known = {(c, corpus.norm(p)) for c, p in res.pop("paths", None) or []}
        if len(_GRAPH_PATHS) > 64:
            _GRAPH_PATHS.clear()
        _GRAPH_PATHS[key] = (time.time(), known, sum((res.get("counts") or {}).values()))
        return known, res

    def _graph_reprocess_status(self):
        """Which profile the documents of the caller's scope were extracted with
        (counts only), how many synced files never reached the graph, and the
        current or last reprocessing run."""
        ctx = self._graph_request()
        if ctx is None:
            return
        user, _, req_scope, access, scope_body = ctx
        visible = _visible(access)
        got = self._graph_known_paths(user, scope_body, "", fresh=False, limit=1)
        if got is None:
            return
        known, res = got
        self._send(200, {"ok": True, "current": res.get("current"),
                         "counts": res.get("counts") or {},
                         "stale_total": res.get("stale_total", 0),
                         "partial_total": res.get("partial_total", 0),
                         "absent_total": len(_graph_absent(known, req_scope, visible)),
                         "can_start": self._is_graph_admin(user),
                         "source": _reprocess_source(),
                         "source_ready": _reprocess_source_ready(),
                         "run": REPROCESS.status(
                             lambda p: req_scope.contains_path(p) and visible(p))})

    def _graph_reprocess_start(self):
        """A graph administrator sends the documents of their scope through
        extraction again: first the synced files the graph never got, then those
        an older or unknown profile extracted; optionally below one folder."""
        ctx = self._graph_request()
        if ctx is None:
            return
        user, payload, req_scope, access, scope_body = ctx
        if not self._graph_admin(user):
            return
        prefix = str(payload.get("path_prefix") or "").strip()
        prefix = corpus.norm(prefix).rstrip("/") if prefix else ""
        if prefix and not req_scope.contains_path(prefix):
            self._send(403, {"ok": False, "error": "folder outside the request scope"})
            return
        if not _reprocess_source_ready():
            self._send(503, {"ok": False, "error": "ViVeSecBox not connected: the files "
                                                   "cannot be fetched again"})
            return
        got = self._graph_known_paths(user, scope_body, prefix, fresh=True, limit=20000)
        if got is None:
            return
        known, res = got
        visible = _visible(access)
        docs = _graph_absent(known, req_scope, visible, prefix) + [
            d for d in res.get("stale") or []
            if req_scope.contains_path(d.get("source_path") or "")
            and visible(d.get("source_path") or "")
            and not _own_output(d.get("source_path") or "")]
        try:
            run = REPROCESS.start(user, docs, res.get("current"), prefix)
        except reprocess.ReprocessError as e:
            self._send(409, {"ok": False, "error": str(e)})
            return
        sys.stderr.write("[adapter] graph: reprocessing %d documents (%s) by %s\n"
                         % (len(docs), prefix or "whole scope", user))
        self._send(200, {"ok": True, "run": run})

    def _graph_import_sources(self):
        """The profile's structured sources (E28), for a graph administrator."""
        ctx = self._graph_request()
        if ctx is None or not self._import_admin(ctx[0]):
            return
        res = self._graph_post("/import/sources", {})
        if res is not None:
            self._send(200, res)

    def _graph_import_learning(self, path, keys):
        """E28b (graph source_learning.py), for a graph administrator: which
        source a file fits (inspect), a draft of a new source from a sample file
        (learn: the local model reads its first rows; the answer and this log
        carry no cell value), and the next profile version with an accepted
        draft or with other names of a source's columns (apply: validated, not
        saved -- the administrator saves it through profile/set)."""
        ctx = self._graph_request()
        if ctx is None:
            return
        user, payload = ctx[0], ctx[1]
        allowed = self._import_admin if path == "/import/inspect" else self._graph_admin
        if not allowed(user):
            return
        body = {k: payload[k] for k in keys if payload.get(k) is not None}
        if path == "/import/learn":
            body["model"] = payload.get("model", True) is not False
        try:
            # The one model call of learn waits its turn on the GPU.
            res = GRAPH.post(path, body, timeout=max(GRAPH.timeout, 600)
                             if path == "/import/learn" else GRAPH.timeout)
        except graph.GraphError as e:
            self._send(e.status, e.body)
            return
        if path == "/import/learn":
            sys.stderr.write("[adapter] graph: source learning (%d columns, model %s) by %s\n"
                             % (len(res.get("columns") or []), res.get("model"), user))
        elif path != "/import/inspect":
            sys.stderr.write("[adapter] graph: %s -> profile v%s (unsaved) by %s\n" % (
                path, (res.get("profile") or {}).get("version"), user))
        self._send(200, dict(res, ok=True))

    def _graph_import_inspect(self):
        self._graph_import_learning("/import/inspect", ("filename", "content_b64", "sheet"))

    def _graph_import_learn(self):
        self._graph_import_learning("/import/learn", ("filename", "content_b64", "sheet"))

    def _graph_import_learn_apply(self):
        self._graph_import_learning("/import/learn/apply", ("draft", "name"))

    def _graph_import_aliases_apply(self):
        self._graph_import_learning("/import/aliases/apply", ("source", "aliases"))

    def _graph_import(self):
        """A graph administrator imports a periodic export (graph_service/table_formats.py) of a
        structured source into a folder of their scope (E28). The records live
        in the graph -- the file is not stored on a drive or in the RAG; only the
        open text of a source the profile marks `rag` (E29) is copied to the RAG
        (record_rag.py) -- and each is visible to a caller who may read the folder
        (its rule now and as it changes) AND whom the record's own rule (the
        profile: e.g. its institution's group) admits."""
        ctx = self._graph_request()
        if ctx is None:
            return
        user, payload, req_scope, access, _ = ctx
        if not self._import_admin(user):
            return
        raw_folder = str(payload.get("folder") or "").strip()
        folder = corpus.norm(raw_folder).rstrip("/") if raw_folder else ""
        if not folder or ".." in folder.split("/") or not req_scope.contains_path(folder) \
                or not _visible(access)(folder):
            self._send(403, {"ok": False, "error": "folder outside the request scope"})
            return
        node = MIRROR.get(folder)
        if node is None:
            try:
                known = _store_folder_indexed(folder)
            except Exception as e:  # noqa: BLE001 - the index is down; nothing was imported
                sys.stderr.write("[adapter] graph: import folder %s not indexed: %s\n" % (folder, e))
                self._send(503, {"ok": False, "error": "the folder could not be indexed"})
                return
            node = {"file": False} if known else None
        if node is None or node.get("file"):
            self._send(404, {"ok": False, "error": "no such folder"})
            return
        body = {"corpus_id": corpus.corpus_id_of_path(folder), "folder": folder,
                "acl": _flat_acl(folder)}
        for key in ("source", "as_of", "filename", "content_b64", "mode"):
            if payload.get(key) is not None:
                body[key] = payload[key]
        body["force"] = payload.get("force") is True
        body["wait"] = _graph_wait(payload, 60)
        res = self._graph_post("/import/records", body)
        if res is None:
            return
        stats = (res.get("import") or {}).get("stats") or {}
        sys.stderr.write("[adapter] graph: import %s (%s, %s) into %s by %s: %s\n" % (
            body.get("source"), body.get("as_of"), stats.get("mode"), folder, user,
            {k: stats.get(k) for k in ("records", "created", "updated", "removed")}))
        self._send(200, self._record_rag_after(res, body["wait"]))

    def _record_rag_after(self, res, wait=0):
        """A finished import's folder gets its RAG copy aligned (E29), once per
        job; the answer carries how far that got (waiting up to `wait` s)."""
        item = res.get("import") or {}
        folder = str(item.get("source_path") or "")
        if item.get("status") != "done" or not folder:
            return res
        job = item.get("job")
        if job not in _RECORD_RAG_JOBS:
            _RECORD_RAG_JOBS.add(job)
            if len(_RECORD_RAG_JOBS) > 1000:
                _RECORD_RAG_JOBS.clear()
            RECORD_RAG.request(folder)
        state = RECORD_RAG.wait(folder, min(wait, 120)) if wait else RECORD_RAG.status(folder)
        return dict(res, rag=state)

    def _graph_import_status(self):
        ctx = self._graph_request()
        if ctx is None or not self._import_admin(ctx[0]):
            return
        wait = _graph_wait(ctx[1], 0)
        res = self._graph_post("/import/status", {"job": str(ctx[1].get("job") or ""),
                                                  "wait": wait})
        if res is not None:
            self._send(200, self._record_rag_after(res, wait))

    def _graph_import_rag(self):
        """A graph administrator aligns (`sync`: true) or asks about the RAG copy
        of a folder's structured records (E29)."""
        ctx = self._graph_request()
        if ctx is None:
            return
        user, payload, req_scope, access, _ = ctx
        if not self._import_admin(user):
            return
        raw_folder = str(payload.get("folder") or "").strip()
        folder = corpus.norm(raw_folder).rstrip("/") if raw_folder else ""
        if not folder or ".." in folder.split("/") or not req_scope.contains_path(folder) \
                or not _visible(access)(folder):
            self._send(403, {"ok": False, "error": "folder outside the request scope"})
            return
        if payload.get("sync") is True:
            RECORD_RAG.request(folder)
        wait = _review_int(payload, "wait", 0)
        state = RECORD_RAG.wait(folder, min(wait, 300)) if wait else RECORD_RAG.status(folder)
        self._send(200, {"ok": True, "folder": folder, "rag": state})

    def _graph_reprocess_cancel(self):
        ctx = self._graph_request()
        if ctx is None:
            return
        user = ctx[0]
        if not self._graph_admin(user):
            return
        REPROCESS.cancel()
        sys.stderr.write("[adapter] graph: reprocessing cancelled by %s\n" % user)
        self._send(200, {"ok": True, "run": REPROCESS.status()})

    def _graph_review_list(self):
        ctx = self._graph_request(bound=True)
        if ctx is None:
            return
        _, payload, _, _, scope_body = ctx
        body = dict(scope_body, limit=_review_int(payload, "limit", 100) or 100,
                    offset=_review_int(payload, "offset", 0))
        for key in ("q", "reason"):
            if payload.get(key):
                body[key] = str(payload[key])[:200]
        if payload.get("include_role_mismatch") is True:
            body["include_role_mismatch"] = True
        res = self._graph_post("/review/list", body)
        if res is not None and self._log_graph(ctx, "graph:review", "", []):
            self._send(200, res)

    def _graph_review_decide(self):
        """One pair ({a, b}) or many ({pairs: [{a, b}]}); the graph skips, and
        reports, a pair that is no longer open in the caller's scope."""
        ctx = self._graph_request()
        if ctx is None:
            return
        user, payload, _, _, scope_body = ctx
        if not self._graph_admin(user):
            return
        body = dict(scope_body, decision=str(payload.get("decision") or ""), by=user)
        if "pairs" in payload:
            pairs = payload.get("pairs")
            body["pairs"] = [{"a": str(p.get("a") or ""), "b": str(p.get("b") or "")}
                             for p in pairs if isinstance(p, dict)] \
                if isinstance(pairs, list) else pairs
        else:
            body.update(a=str(payload.get("a") or ""), b=str(payload.get("b") or ""))
        res = self._graph_post("/review/decide", body)
        if res is not None:
            sys.stderr.write("[adapter] graph: review %s x%s by %s\n" % (
                res.get("decided"), res.get("done", 1), user))
            self._send(200, res)

    def _graph_review_history(self):
        """Decisions newest first, as far as the caller may see both people."""
        ctx = self._graph_request(bound=True)
        if ctx is None:
            return
        user, payload, _, _, scope_body = ctx
        res = self._graph_post("/review/history", dict(
            scope_body, limit=_review_int(payload, "limit", 100) or 100,
            offset=_review_int(payload, "offset", 0)))
        if res is not None and self._log_graph(ctx, "graph:review-history", "", []):
            self._send(200, dict(res, can_undo=self._is_graph_admin(user)))

    def _graph_review_undo(self):
        """A graph administrator takes a decision back; the pair is open again."""
        ctx = self._graph_request()
        if ctx is None:
            return
        user, payload, _, _, scope_body = ctx
        if not self._graph_admin(user):
            return
        res = self._graph_post("/review/undo", dict(
            scope_body, a=str(payload.get("a") or ""), b=str(payload.get("b") or ""), by=user))
        if res is not None:
            sys.stderr.write("[adapter] graph: review %s undone by %s (%s documents)\n" % (
                res.get("undone"), user, res.get("documents", 0)))
            self._send(200, dict(res, ok=True))

    def _graph_profile_get(self):
        ctx = self._graph_request()
        if ctx is None:
            return
        user = ctx[0]
        res = self._graph_post("/profile/get", {})
        if res is None:
            return
        templates = self._graph_post("/profile/templates", {})
        if templates is None:
            return
        self._send(200, {"ok": True, "profile": res.get("profile"),
                         "templates": templates.get("templates"),
                         "can_edit": self._is_graph_admin(user),
                         "can_import": self._can_import(user)})

    def _graph_profile_set(self):
        """A graph administrator saves the profile as a new version; `dry_run`
        only validates it and says whether documents must be read again (the
        editor's summary before saving)."""
        ctx = self._graph_request()
        if ctx is None:
            return
        user, payload, _, _, _ = ctx
        if not self._graph_admin(user):
            return
        dry_run = payload.get("dry_run") is True
        res = self._graph_post("/profile/set", {"profile": payload.get("profile"),
                                                "dry_run": dry_run})
        if res is not None:
            if not dry_run:
                sys.stderr.write("[adapter] graph: profile set to %s v%s by %s\n" % (
                    (res.get("profile") or {}).get("id"),
                    (res.get("profile") or {}).get("version"), user))
            self._send(200, res)

    def _graph_profile_template(self):
        """A bundled profile template whole, for the editor's comparison before a
        switch (graph administrators)."""
        ctx = self._graph_request()
        if ctx is None:
            return
        user, payload, _, _, _ = ctx
        if not self._graph_admin(user):
            return
        res = self._graph_post("/profile/template", {"id": str(payload.get("id") or "")})
        if res is not None:
            self._send(200, res)

    def _graph_profile_suggest(self):
        """What extraction kept that the profile lacks (E26e, graph
        profile_suggest.py), over the documents this administrator may see:
        labels, counts and entity kinds only, never a quote or a name. The one
        model call waits its turn on the GPU, hence the longer timeout."""
        ctx = self._graph_request()
        if ctx is None:
            return
        user, payload, _, _, scope_body = ctx
        if not self._graph_admin(user):
            return
        body = dict(scope_body, model=payload.get("model", True) is not False)
        try:
            res = GRAPH.post("/profile/suggest", body, timeout=max(GRAPH.timeout, 600))
        except graph.GraphError as e:
            self._send(e.status, e.body)
            return
        sys.stderr.write("[adapter] graph: profile suggestions (%d, model %s) for %s\n"
                         % (len(res.get("items") or []), res.get("model"), user))
        self._send(200, dict(res, ok=True))

    def _graph_profile_suggest_apply(self):
        """The next profile version from the accepted suggestions, validated by
        the graph but not saved: the administrator saves it (profile/set)."""
        ctx = self._graph_request()
        if ctx is None:
            return
        user, payload, _, _, _ = ctx
        if not self._graph_admin(user):
            return
        res = self._graph_post("/profile/suggest/apply", {"items": payload.get("items")})
        if res is not None:
            self._send(200, dict(res, ok=True))

    def _graph_dossier(self):
        """One entity's relations as DOCX/PDF with a source list. Returned as
        base64 JSON (the ViVeSecBox tunnel does not carry binary bodies) plus
        the markdown, so the UI can also save it to the drive via /ui/save."""
        ctx = self._graph_request(bound=True)
        if ctx is None:
            return
        user, payload, req_scope, access, scope_body = ctx
        fmt = docgen.normalize_format(payload.get("format") or "docx")
        bound_id = str(payload.get("id") or "")
        if fmt not in ("docx", "pdf", "md"):
            self._send(400, {"ok": False, "error": "format must be docx, pdf or md"})
            return
        check = _visible(access)
        try:
            built = dossier.build(
                GRAPH, scope_body, lambda p: req_scope.contains_path(p) and check(p),
                str(payload.get("id") or ""), str(payload.get("lang") or "en").lower(),
                _actor_label(self._caller) if self._caller is not None else user,
                [root.rstrip("/").rsplit("/", 1)[-1] for root in req_scope.drive_roots])
        except graph.GraphError as e:
            self._send(e.status, e.body)
            return
        if built is None:
            self._send(404, {"ok": False, "error": "not found"})
            return
        text, title = built
        if not self._log_graph(ctx, "export:dossier", bound_id, []):
            return
        content, fmt = docgen.render(text, fmt, title=title, frame=TEMPLATES.docx_frame(),
                                     lang=docgen.normalize_lang(payload.get("lang")),
                                     logo=_company_logo(),
                                     slogan=_company_slogan(docgen.normalize_lang(
                                         payload.get("lang"))))
        safe = re.sub(r"[^\w\- ]+", "", title, flags=re.UNICODE).strip().replace(" ", "_")
        sys.stderr.write("[adapter] graph: dossier (%s) by %s\n" % (fmt, user))
        self._send(200, {"ok": True, "name": docgen.with_extension(safe or "dossier", fmt),
                         "format": fmt, "content_type": docgen.content_type(fmt),
                         "size": len(content), "text": text,
                         "content_b64": base64.b64encode(content).decode("ascii")})

    def _investigation_run(self, ctx):
        """The investigation a request names ({start, levels, drives}), run again
        with the caller's scope and access now, as the answer ran it: {run, inv,
        start, levels, lang, audit_id, prof, config}, or None after the refusal."""
        _, payload, req_scope, access, _ = ctx
        start, levels = investigation_export.parse_request(payload)
        shared = investigation_export.parse_shared_contact(payload)
        lang = investigation_export.lang_code(payload.get("lang"))
        audit_id = re.sub(r"[^\w\-]", "", str(payload.get("audit_id") or ""))[:64]
        try:
            built = _rebuild_investigation(req_scope, access, start, levels, lang, shared)
        except RagError as e:
            self._send(e.status, e.body)
            return None
        return dict(built, start=start, levels=levels, lang=lang, audit_id=audit_id,
                    shared_contact=shared)

    def _graph_investigation_graph(self):
        """The subgraph of one investigation table (BV 1.3 / 2.3) in the
        /query/neighborhood shape, rebuilt like the export: the rows' people,
        the links that reached them (through a shared entity: the entity and
        both halves) and the identifiers and places they hold -- each with the
        evidence the caller may see now; a row the adapter hides drops out
        with all reached only through it. Each row's level and path come too."""
        ctx = self._graph_request(bound=True)
        if ctx is None:
            return
        user = ctx[0]
        built = self._investigation_run(ctx)
        if built is None:
            return
        start, levels, inv = built["start"], built["levels"], built["inv"]
        sub = built["run"].investigation_graphs[0]
        sources = [d.get("source_path") for d in sub["documents"].values()]
        if not self._log_graph(ctx, "graph:investigation", json.dumps(
                {"start": start, "levels": levels, "audit_id": built["audit_id"] or None,
                 "rows": len(inv["rows"]), "nodes": len(sub["nodes"]),
                 "edges": len(sub["edges"])}, ensure_ascii=False, sort_keys=True), sources):
            return
        sys.stderr.write("[adapter] graph: investigation subgraph (%d nodes, %d edges) by %s\n"
                         % (len(sub["nodes"]), len(sub["edges"]), user))
        if ctx[1].get("compact") is True:
            sub = graph.compact_picture(sub)
        self._send(200, dict(sub, ok=True, start=start, levels=levels,
                             shared_contact=built["shared_contact"]))

    def _graph_investigation_summaries(self):
        """Per-person summaries of one investigation (BV 1.4 / 2.4) as a
        background job in the heavy slot. Checked now (purpose, scope, the
        table is visible); the job rebuilds the table when it runs, with this
        request's scope and access, and reads only what is visible then. The
        client names the start, the levels, the drives and optionally `ids` --
        people of the table to narrow to -- never rows or documents."""
        ctx = self._graph_request(bound=True)
        if ctx is None:
            return
        user, payload, req_scope, access, _ = ctx
        if not JOBS.enabled():
            self._send(503, {"ok": False, "error": "background jobs are not available"})
            return
        try:
            ids = person_summary.parse_ids(payload.get("ids"))
        except ValueError as e:
            self._send(400, {"ok": False, "error": str(e)})
            return
        built = self._investigation_run(ctx)
        if built is None:
            return
        persons = person_summary.people(built["inv"], ids)
        if not persons:
            self._send(404, {"ok": False, "error": "none of these people is in the investigation"})
            return
        drive = self._bound_drive
        if HEAVY_SCHEDULER.draining():
            self._send(*_DRAINING_REFUSAL)
            return
        job_id = uuid.uuid4().hex
        request = {"kind": "person_summaries",
                   "query": person_summary.title(_LANG_NAMES.get(built["lang"]), built["start"]),
                   "action": None, "start": built["start"], "levels": built["levels"],
                   "shared_contact": built["shared_contact"],
                   "ids": ids, "lang": built["lang"], "audit_id": built["audit_id"],
                   "scope_drives": list(req_scope.drive_roots), "origin": "background",
                   "profile": "grounded", "access": access.to_dict(), "purpose": self._bound}
        JOBS.create(job_id, user, drive, request)
        try:
            position = HEAVY_SCHEDULER.submit(job_id, user, drive, (job_id, user, drive),
                                              worker=_summary_worker)
        except scheduler.QueueFull as e:
            _drop_refused(user, drive, job_id)
            if isinstance(e, scheduler.Draining):
                self._send(*_DRAINING_REFUSAL)
            else:
                self._send(429, {"ok": False, "error": str(e)})
            return
        sys.stderr.write("[adapter] graph: person summaries queued (%d people) by %s\n"
                         % (min(len(persons), PERSON_SUMMARY["max_persons"]), user))
        self._send(202, {"ok": True, "job_id": job_id, "status": "pending",
                         "job_status": "queued", "queue_position": position,
                         "people": len(persons),
                         "summarised": min(len(persons), PERSON_SUMMARY["max_persons"])})

    def _graph_investigation_export(self):
        """One investigation table as XLSX (BV 1.5 / 2.5). The table is built
        again here, with the caller's scope and access now -- never taken from
        the answer or the client, which names only the start, the levels and the
        drives (narrowing only). `deliver`: "download" (base64 JSON, as the
        dossier) or "drive" (session store + ws-fs, as /ui/save)."""
        ctx = self._graph_request(bound=True)
        if ctx is None:
            return
        user, payload, req_scope, _, _ = ctx
        deliver = str(payload.get("deliver") or "download")
        if deliver not in ("download", "drive"):
            self._send(400, {"ok": False, "error": "deliver must be download or drive"})
            return
        built = self._investigation_run(ctx)
        if built is None:
            return
        inv, start, levels, lang = built["inv"], built["start"], built["levels"], built["lang"]
        audit_id, domain, cfg = built["audit_id"], built["prof"], built["config"]
        inv = investigation_export.with_personal_data(built["run"], inv, INVESTIGATION_XLSX,
                                                      domain)
        sources = list(dict.fromkeys(r["source"] for r in inv["rows"] if r.get("source")))
        if not self._log_graph(ctx, "export:investigation", json.dumps(
                {"start": start, "levels": levels, "audit_id": audit_id or None,
                 "rows": len(inv["rows"])}, ensure_ascii=False, sort_keys=True), sources):
            return
        content, name, _ = investigation_export.build(inv, lang, investigation_export.with_layout(
            INVESTIGATION_XLSX, TEMPLATES.layout()), {
            "user": _actor_label(self._caller) if self._caller is not None else user,
            "drives": [r.rstrip("/").rsplit("/", 1)[-1]
                                     for r in req_scope.drive_roots],
            "case_ref": self._bound.get("case_ref"),
            "legal_basis": self._bound.get("legal_basis"), "audit_id": audit_id,
            "prof": domain, "config": cfg, "name_join": GRAPH_NAME_JOIN,
            "logo": _company_logo(), "frame": TEMPLATES.docx_frame()})
        name = docgen.with_extension(name, "xlsx")
        summary = {"rows": len(inv["rows"]), "truncated": bool(inv.get("truncated")),
                   "levels": levels}
        sys.stderr.write("[adapter] graph: investigation export (%d rows, %s) by %s\n"
                         % (len(inv["rows"]), deliver, user))
        if deliver == "drive":
            self._send(200, dict(self._deliver(user, self._bound_drive, name, content,
                                               "xlsx"), **summary))
            return
        self._send(200, dict({"ok": True, "name": name, "format": "xlsx",
                              "content_type": docgen.content_type("xlsx"),
                              "size": len(content),
                              "content_b64": base64.b64encode(content).decode("ascii")},
                             **summary))

    def _files_download(self, query):
        vvs = self._read_vvs()
        if vvs is None:
            return
        user, drive = vvs
        name = (urllib.parse.parse_qs(query or "").get("name") or [""])[0]
        data = FILES.get(user, drive, name) if name else None
        if data is None:
            self._send(404, {"ok": False, "error": "no such stored file"})
            return
        safe = filestore.safe_name(name)
        ext = safe.rsplit(".", 1)[-1].lower() if "." in safe else ""
        ctype = (docgen.content_type(ext) if docgen.stored_format(ext)
                 else "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Disposition",
                         'attachment; filename="%s"' % safe.replace('"', "_"))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _drive_file_path_from_query(self, query):
        return (urllib.parse.parse_qs(query or "").get("path") or [""])[0]

    @staticmethod
    def _drive_file_encoding_from_query(query):
        return (urllib.parse.parse_qs(query or "").get("encode") or [""])[0]

    def _drive_file_post(self):
        """POST twin of the GET below.

        The ViVeSecBox tunnel forwards the request path but NOT the query
        string, so an embedded UI cannot name the file in the URL; measured on
        the demo box, where every embedded GET arrived as a bare
        `/api/v1/ui/file` and was answered 400. The body survives the tunnel.

        The query is still honoured as a fallback: which of the two the tunnel
        preserves is its implementation detail, and the client sends both.
        `encode: "base64"` asks for the document as JSON (_send_document).
        """
        payload = self._read_json()
        query = getattr(self, "_post_query", "")
        path = (payload.get("path") or "").strip()
        if not path:
            path = self._drive_file_path_from_query(query)
        encode = str(payload.get("encode") or "").strip() \
            or self._drive_file_encoding_from_query(query)
        self._drive_file(path, encode)

    def _drive_file(self, raw_path, encode=""):
        """Serve one drive file, fetched from the ViVeSecBox over ws-fs.

        The document itself never lives on the AI Box, so a citation can only
        be shown in full by asking the box for it. The box applies its own
        access rules; the scope is checked here as well, so naming a file in a
        drive this request was not granted never reaches the channel.
        """
        # Set on every request: a kept-alive connection reuses the handler.
        self._document_b64 = (encode or "").strip().lower() == "base64"
        found = self._readable_drive_file(raw_path, self._send_record)
        if found is None:
            return
        path, held = found
        if held:
            # Standalone, or a local room: the box holds the original itself (E27 S5).
            self._send_stored_file(path)
            return
        content = self._box_file_bytes(path)
        if content is not None:
            self._send_document(path, len(content), [content])

    def _readable_drive_file(self, raw_path, on_record):
        """(path, held) of a drive file this request may read, or None after the
        refusal. `held`: the box's own store has it (standalone, a local room),
        else it is on a ViVeSecBox drive. A structured record cited from the RAG
        goes to `on_record(user, drive, path)` instead."""
        if self._locked_guard():
            return None
        vvs = self._read_vvs()
        if vvs is None:
            return None
        user, drive = vvs
        if not raw_path:
            self._send(400, {"ok": False, "error": "Missing 'path'"})
            return None
        path = corpus.norm(raw_path)
        if _record_path(path) and MIRROR.get(path) is None:
            on_record(user, drive, path)
            return None
        held = INTEGRATION == integration.MODE_STANDALONE or corpus.is_local(path)
        if held:
            # The store resolves names in NFC; the scope and the ACL must judge
            # that same spelling, or an NFD name would pass a rule set on the
            # NFC one and still open the file.
            try:
                path = STORE.canonical(path)
            except drivestore.StoreError:
                self._send(404, {"ok": False, "error": "not-found"})
                return None
        req_scope = _resolve_scope(self.headers, user, drive, self._caller)
        if not req_scope.contains_path(path):
            self._send(403, {"ok": False,
                             "error": "file outside the request scope"})
            return None
        if not ACL.allows(path, self._access(), MIRROR.acl_of):
            # Same answer as a file the box does not have (E03).
            self._send(404, {"ok": False, "error": "not-found"})
            return None
        if held and _store_scanning(path):
            # Saved a moment ago, still in the scan: the viewer asks again.
            self._send(409, {"ok": False, "error": "scanning"})
            return None
        return path, held

    def _box_file_bytes(self, path):
        """The content of a ViVeSecBox drive file over ws-fs, or None after the
        refusal (the box applies its own access rules too)."""
        box_user = self._box_user()
        if box_user is None:
            self._send(404, {"ok": False, "error": "not-found"})
            return None
        try:
            header, content = WSFS.get_file(box_user, path, timeout=GETFILE_TIMEOUT)
        except wsfs.ChannelError as e:
            self._send(503, {"ok": False, "reason": "no-channel",
                             "error": "ViVeSecBox not connected: %s" % e})
            return None
        error = (header or {}).get("error")
        if error:
            status = {"permission": 403, "not-found": 404,
                      "missing": 404, "temporary": 503}.get(error, 502)
            self._send(status, {"ok": False, "error": error})
            return None
        if not content:
            self._send(502, {"ok": False,
                             "error": "the box returned no file content"})
            return None
        return content

    def _drive_file_preview(self):
        """POST /api/v1/ui/file/preview {path}: an office document the browser
        cannot show (spreadsheet, Word, presentation) as its text and tables,
        read by the RAG's extractor (/rag/extract_document) under the same scope
        and ACL as /ui/file. The formatting is not kept: a simplified view."""
        payload = self._read_json()
        found = self._readable_drive_file(
            str(payload.get("path") or "").strip(),
            lambda *_: self._send(415, {"ok": False, "error": "unsupported"}))
        if found is None:
            return
        path, held = found
        name = path.rsplit("/", 1)[-1]
        if os.path.splitext(name)[1].lower() not in PREVIEW_EXTENSIONS:
            self._send(415, {"ok": False, "error": "unsupported"})
            return
        if held:
            try:
                content = STORE.read_bytes(path) if _store_holds(path) else None
            except drivestore.StoreError:
                content = None
            if content is None:
                self._send(404, {"ok": False, "error": "not-found"})
                return
        else:
            content = self._box_file_bytes(path)
            if content is None:
                return
        try:
            reply = rag_post_json("/rag/extract_document", {
                "path": name, "content_b64": base64.b64encode(content).decode("ascii"),
                "max_rows": PREVIEW_MAX_ROWS})
        except RagError as e:
            error = {413: "too_large", 415: "unsupported", 422: "unreadable",
                     503: "busy"}.get(e.status, "extractor_failed")
            self._send(e.status if e.status in (413, 415, 422, 503) else 502,
                       {"ok": False, "error": error})
            return
        except (OSError, ValueError) as e:
            sys.stderr.write("[adapter] file preview: the extractor is not reachable: %s\n" % e)
            self._send(503, {"ok": False, "error": "extractor_unreachable"})
            return
        self._send(200, _preview_of((reply or {}).get("document") or {}))

    def _send_record(self, user, drive, path):
        """A structured record cited from the RAG (E29: a log or ODIN entry) has
        no file behind it on any box: its text comes from the RAG, which applies
        the folder's ACL AND the record's own rule for this caller. A protected
        record part, a path outside the scope or one the caller may not read
        all answer the same 404 as a record that does not exist."""
        req_scope = _resolve_scope(self.headers, user, drive, self._caller)
        access = self._access()
        if ".." in path.split("/") or _protected_record_path(path) \
                or not req_scope.contains_path(path):
            self._send(404, {"ok": False, "error": "not-found"})
            return
        if not ACL.allows(path, access, MIRROR.acl_of):
            self._send(404, {"ok": False, "error": "not-found"})
            return
        try:
            corpus_id = req_scope.corpus_id_for_path(path)
        except ValueError:
            self._send(404, {"ok": False, "error": "not-found"})
            return
        res = rag_post_json("/rag/document_context",
                            {"corpus_id": corpus_id, "tenant_id": TENANT_ID,
                             "source_path": path, "max_context_tokens": 8000,
                             "access": access.as_rag()})
        contexts = [c for c in res.get("contexts") or []
                    if corpus.norm(c.get("source_path") or "") == path]
        if not contexts:
            self._send(404, {"ok": False, "error": "not-found"})
            return
        text = "\n\n".join(c.get("text") or "" for c in contexts).encode("utf-8")
        name = path.rsplit("/", 1)[-1] or "record"
        if getattr(self, "_document_b64", False):
            self._send_encoded_document(name + ".txt", "text/plain; charset=utf-8", text)
            return
        self._send_bytes(200, "text/plain; charset=utf-8", text, {
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": _content_disposition("inline", name + ".txt")})

    def _send_document(self, path, size, blocks):
        name = path.rsplit("/", 1)[-1] or "document"
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        ctype = _INLINE_TYPES.get(ext)
        if getattr(self, "_document_b64", False):
            self._send_encoded_document(name, ctype or "application/octet-stream",
                                        b"".join(blocks))
            return
        disposition = "inline" if ctype else "attachment"
        self.send_response(200)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        # Without nosniff the browser could still sniff an octet-stream body
        # into HTML and run it in our origin.
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Disposition", _content_disposition(disposition, name))
        self.send_header("Content-Length", str(size))
        self.end_headers()
        for block in blocks:
            self.wfile.write(block)

    def _send_encoded_document(self, name, content_type, content):
        """The document as JSON with base64 content (`encode: "base64"`, R-M15).
        Embedded in the ViVeSecBox the UI cannot take the raw body: the frame
        socket hands the page text, which breaks a binary document (a PDF came
        through with blank pages). The UI asks for this form there."""
        self._send(200, {"ok": True, "name": name, "content_type": content_type,
                         "size": len(content),
                         "content_b64": base64.b64encode(content).decode("ascii")})

    def _send_stored_file(self, path):
        try:
            opened = STORE.open_file(path) if _store_holds(path) and not _store_video(path) else None
        except drivestore.StoreError:
            opened = None
        if opened is None:
            self._send(404, {"ok": False, "error": "not-found"})
            return
        handle, size = opened
        with handle:
            self._send_document(path, size, iter(lambda: handle.read(1024 * 1024), b""))

    # -- the box's own file store (E27 S5) --------------------------------------
    def _store_refusal(self, error):
        self._send(error.status, {"ok": False, "error": error.code, "message": str(error)})

    def _store_context(self, write=False):
        """(user, scope, access, visible, writer) of a store call, or None after
        the refusal. The store holds every room of a standalone box and the
        local rooms of a paired one (P3); the ViVeSecBox's drives are not here."""
        if INTEGRATION != integration.MODE_STANDALONE and not STORE.enabled:
            self._send(404, {"ok": False, "error": "not available in this mode"})
            return None
        if not STORE.enabled:
            self._send(503, {"ok": False, "error": "store_disabled"})
            return None
        if write and self._locked_guard():
            return None
        vvs = self._read_vvs()
        if vvs is None:
            return None
        user, drive = vvs
        req_scope = _resolve_scope(self.headers, user, drive, self._caller)
        access = self._access()
        writer = self._store_writer()
        if write and not writer:
            self._send(403, {"ok": False, "error": "not_allowed"})
            return None
        return {"user": user, "scope": req_scope, "access": access,
                "visible": _visible(access), "writer": writer}

    def _store_path(self, ctx, raw):
        """The canonical path of a store call, or None after the refusal: the
        path must be valid, inside the request scope and visible to the caller."""
        path = STORE.canonical(raw)
        if not ctx["scope"].contains_path(path):
            self._send(403, {"ok": False, "error": "path outside the request scope"})
            return None
        if not ctx["visible"](path):
            self._send(404, {"ok": False, "error": "not-found"})
            return None
        return path

    def _store_info(self):
        ctx = self._store_context()
        if ctx is None:
            return
        scanner = None
        if ctx["writer"] and UPLOAD_SCAN != drivestore.SCAN_OFF:
            try:
                scanner = {"ok": CLAMD.ping()}
            except clamd.ScanUnavailable:
                scanner = {"ok": False}
        extensions = STORE.extensions
        self._send(200, {
            "ok": True, "writable": ctx["writer"], "max_bytes": STORE.max_bytes,
            "extensions": None if extensions is None else sorted(extensions),
            "video": {"max_bytes": VIDEOS.max_bytes, "max_seconds": VIDEOS.max_seconds,
                      "extensions": sorted(video_store.EXTENSIONS),
                      "transcript": VIDEOS.transcript} if VIDEOS.enabled else None,
            "scan": UPLOAD_SCAN, "scanner": scanner,
            "rooms": [root for root in ctx["scope"].drive_roots
                      if _store_holds(root)
                      and (root == ctx["scope"].active_root or ctx["visible"](root))]})

    def _store_list(self):
        ctx = self._store_context()
        if ctx is None:
            return
        payload = self._read_json()
        raw = str(payload.get("path") or "").strip() or ctx["scope"].active_root
        path = self._store_path(ctx, raw)
        if path is None:
            return
        kind = STORE.kind(path)
        if kind == "file":
            self._send(400, {"ok": False, "error": "not_a_folder"})
            return
        indexed = {entry["path"]: entry for entry in MIRROR.get_children(path)}
        if kind is None and not STORE.is_room_root(path) and MIRROR.get(path) is None:
            self._send(404, {"ok": False, "error": "not-found"})
            return
        visible = ctx["visible"]
        entries = []
        for entry in STORE.list_dir(path):
            if not visible(entry["path"]):
                continue
            entry["stored"] = True
            entry["own_output"] = bool(entry.get("file")) and _own_output(entry["path"])
            entry["indexed"] = entry["path"] in indexed and not (
                entry["own_output"] and not _own_outputs_indexed())
            entries.append(entry)
        on_disk = {entry["path"] for entry in entries}
        # Indexed but not held here (a corpus synced before standalone mode):
        # listed so it can be found and deleted, never downloaded.
        for child, meta in sorted(indexed.items()):
            if child in on_disk or not visible(child):
                continue
            try:
                STORE.canonical(child)
            except drivestore.StoreError:
                continue
            entries.append({"path": child, "name": child.rsplit("/", 1)[-1],
                            "file": bool(meta.get("file")), "size": meta.get("size"),
                            "modified": None, "stored": False, "indexed": True})
        entries.sort(key=lambda entry: (bool(entry["file"]), entry["name"].casefold()))
        self._send(200, {"ok": True, "path": path, "room": STORE.room_root(path),
                         "writable": ctx["writer"], "entries": entries})

    def _store_uploads(self):
        ctx = self._store_context()
        if ctx is None:
            return
        records = [record for record in STORE.records(user=ctx["user"])
                   if ctx["scope"].contains_path(record["path"])
                   and ctx["visible"](record["path"])][:200]
        self._send(200, {"ok": True, "uploads": [_upload_view(r) for r in records]})

    def _store_dismiss(self):
        ctx = self._store_context()
        if ctx is None:
            return
        payload = self._read_json()
        if not STORE.dismiss(str(payload.get("id") or ""), ctx["user"]):
            self._send(404, {"ok": False, "error": "not-found"})
            return
        self._send(200, {"ok": True})

    def _refuse_upload(self, status, payload):
        """Answer an upload before reading its body: a small body is read and
        dropped so the client sees the answer, a large one closes the
        connection instead of being received in vain."""
        try:
            length = int(self.headers.get("Content-Length") or -1)
        except ValueError:
            length = -1
        if 0 <= length <= _DRAIN_LIMIT:
            self.rfile.read(length)
        else:
            self.close_connection = True
        self._send(status, payload)

    def _store_upload(self):
        """One file, sent as the raw request body. The target travels in the
        `X-Store-Path` header (percent-encoded UTF-8), never in the URL, so the
        file name stays out of the access logs. `X-Store-Overwrite: 1`
        replaces an existing file.

        The ViVeSecBox tile relays only Content-Type and Accept, so there the
        same upload comes as JSON {path, overwrite, content_b64} instead."""
        ctx = self._store_context(write=True)
        if ctx is None:
            self.close_connection = True
            return
        if self._json_request():
            self._store_upload_json(ctx)
            return
        try:
            raw = urllib.parse.unquote(self.headers.get("X-Store-Path") or "", errors="strict")
            path = self._store_path(ctx, raw)
        except (UnicodeDecodeError, drivestore.StoreError):
            self._refuse_upload(400, {"ok": False, "error": "invalid_path"})
            return
        if path is None:
            self.close_connection = True
            return
        overwrite = (self.headers.get("X-Store-Overwrite") or "").strip() == "1"
        video = _store_video(path)
        limit = VIDEOS.max_bytes if video else STORE.max_bytes
        problem = self._store_upload_problem(path, overwrite, video=video)
        chunked = "chunked" in (self.headers.get("Transfer-Encoding") or "").lower()
        length = None
        if not chunked:
            try:
                length = int(self.headers.get("Content-Length") or "")
            except ValueError:
                problem = problem or (411, "length_required")
        if problem is None and length is not None and length > limit:
            problem = (413, "too_large")
        if problem:
            self._refuse_upload(problem[0], {"ok": False, "error": problem[1]})
            return
        reader = _ChunkedReader(self.rfile) if chunked else self.rfile
        self._store_receive(ctx, reader.read, length, path, overwrite,
                            max_bytes=limit if video else None)

    def _store_upload_problem(self, path, overwrite, *, video=False):
        """(status, error) that refuses an upload to `path`, else None."""
        if STORE.is_room_root(path):
            return (400, "invalid_path")
        if not video and STORE.extensions is not None and \
                drivestore.extension_of(path) not in STORE.extensions:
            return (415, "type_not_allowed")
        if STORE.conflict(path):
            return (409, STORE.conflict(path))
        if not overwrite and STORE.kind(path) == "file":
            return (409, "exists")
        if not overwrite and STORE.pending_for(path):
            return (409, "pending")
        return None

    def _store_upload_json(self, ctx):
        """The tile's upload: JSON {path, overwrite, content_b64}. The body is
        read before the checks, so a refusal answers without draining it."""
        payload = self._read_json_within(STORE.max_bytes * 4 // 3 + 64 * 1024)
        if payload is None:
            return
        raw_path = payload.get("path")
        try:
            path = self._store_path(ctx, raw_path if isinstance(raw_path, str) else "")
        except drivestore.StoreError:
            self._send(400, {"ok": False, "error": "invalid_path"})
            return
        if path is None:
            return
        if _store_video(path):
            self._send(415, {"ok": False, "error": "type_not_allowed"})
            return
        overwrite = payload.get("overwrite") is True
        content = payload.get("content_b64")
        try:
            data = base64.b64decode(content, validate=True) if isinstance(content, str) else None
        except (binascii.Error, ValueError):
            data = None
        problem = self._store_upload_problem(path, overwrite)
        if problem is None and data is None:
            problem = (400, "invalid_content")
        if problem is None and len(data) > STORE.max_bytes:
            problem = (413, "too_large")
        if problem:
            self._send(problem[0], {"ok": False, "error": problem[1]})
            return
        self._store_receive(ctx, io.BytesIO(data).read, len(data), path, overwrite)

    def _store_receive(self, ctx, read, length, path, overwrite, *, max_bytes=None):
        try:
            record = STORE.receive(read, length, ctx["user"], ctx["scope"].active_root,
                                   path, overwrite, max_bytes=max_bytes)
        except drivestore.StoreError:
            self.close_connection = True
            raise
        except (OSError, ValueError):
            self.close_connection = True
            self._send(400, {"ok": False, "error": "incomplete"})
            return
        UPLOADS.submit(record["id"])
        self._send(202, {"ok": True, "upload": _upload_view(record)})

    def _store_mkdir(self):
        ctx = self._store_context(write=True)
        if ctx is None:
            return
        payload = self._read_json()
        path = self._store_path(ctx, str(payload.get("path") or ""))
        if path is None:
            return
        if STORE.kind(path) == "file" or STORE.conflict(path) == "parent_is_file":
            self._send(409, {"ok": False, "error": "exists"})
            return
        created = STORE.make_dirs(path)
        for folder in created:
            _store_index_dir(folder)
        if created:
            STORE.event("mkdir", ctx["user"], path, folders=created)
        self._send(200, {"ok": True, "path": path, "created": created})

    def _store_delete(self):
        """Delete a file or a folder tree: from the index, the mirror and the
        graph first (like drop/tree), then from the disk. Refused when the
        tree holds anything the caller may not see."""
        ctx = self._store_context(write=True)
        if ctx is None:
            return
        payload = self._read_json()
        path = self._store_path(ctx, str(payload.get("path") or ""))
        if path is None:
            return
        if STORE.is_room_root(path):
            self._send(400, {"ok": False, "error": "room_root"})
            return
        on_disk = STORE.walk(path)
        in_index = MIRROR.paths_under(path)
        if not on_disk and not in_index:
            self._send(404, {"ok": False, "error": "not-found"})
            return
        visible = ctx["visible"]
        if not all(visible(p) for p in set(on_disk) | set(in_index)):
            self._send(403, {"ok": False, "error": "not_allowed"})
            return
        STORE.cancel_under(path, ctx["user"])
        res = _store_unindex(path)
        STORE.remove(path)
        STORE.event("delete", ctx["user"], path, entries=len(on_disk) or None,
                    indexed=res.get("deleted_documents"))
        self._send(200, {"ok": True, "path": path, "removed": len(on_disk),
                         "removed_from_index": res.get("deleted_documents", 0)})

    # -- linking a ViVeSecBox user to a local account (P3) --------------------------
    def _link_caller(self):
        """The ViVeSecBox caller of a link call, or None after the refusal. Only
        over mutual TLS: the ViVeSecBox user is the one the channel vouches for."""
        if not (TWO_CHANNEL and LINK.enabled and self._is_mutual_tls()):
            self._send(404, {"ok": False, "error": "Not found: %s" % self.path})
            return None
        caller = self._authenticate_optional_drive()
        if caller is None:
            return None
        if not caller.user:
            self._send(403, {"ok": False, "error": "identity not accepted"})
            return None
        return caller

    def _link_call(self, action):
        caller = self._link_caller()
        if caller is None:
            return
        payload = self._read_json()
        try:
            if action == "status":
                account = LINK.status(caller.user)
            else:
                code = payload.get("code") if isinstance(payload, dict) else None
                if not isinstance(code, str) or not code.strip() or len(code) > 64:
                    self._send(400, {"ok": False, "error": "invalid_code"})
                    return
                account = getattr(LINK, action)(caller.user, code.strip())
        except authlink.LinkError as e:
            self._send(e.status, {"ok": False, "error": e.code})
            return
        if action == "confirm":
            sys.stderr.write("[adapter] link: %r linked to the local account %r\n"
                             % (caller.user, account.get("username")))
        self._send(200, dict({"ok": True}, **account))

    def _web_rooms(self):
        """The drives a local account may choose on the web channel of a paired
        box: its local rooms and, once linked, its ViVeSecBox user's drives.
        Only for the room picker of the web UI; every call is checked again."""
        if not TWO_CHANNEL or self._is_mutual_tls():
            self._send(404, {"ok": False, "error": "Not found: %s" % self.path})
            return
        caller = self._authenticate_optional_drive()
        if caller is None:
            return
        self._send(200, {"ok": True, "drives": _web_drives(caller),
                         "vvs_user": caller.vvs_user or None})

    def _link_preview(self):
        self._link_call("preview")

    def _link_confirm(self):
        self._link_call("confirm")

    def _link_status(self):
        self._link_call("status")

    # -- the user's own profile (F1, user_profile.py) ----------------------------
    # POST with a JSON body (the tile drops a GET's query string). No user is
    # named: the profile is always the authenticated caller's own.
    def _user_profile_call(self):
        """(caller, body) of a profile call, or None after the refusal."""
        caller = self._authenticate_optional_drive()
        if caller is None:
            return None
        if not caller.user:
            self._send(403, {"ok": False, "error": "identity not accepted"})
            return None
        payload = self._read_json_within(user_profile.MAX_BODY)
        if payload is None:
            return None
        named = payload.get("user")
        if named not in (None, "", caller.user):
            self._send(403, {"ok": False, "error": "forbidden"})
            return None
        return caller, payload

    def _user_profile_answer(self, state, user=None):
        body = {"ok": True, "revision": state["revision"], "profile": state["profile"],
                "updated_at": state.get("updated_at"),
                "filled": user_profile.is_filled(state["profile"]),
                "snoozed": state.get("nudge_until", 0) > USER_PROFILES.now()}
        if user:
            body["owner"] = user_profile.owner_key(user)
        # An unreadable stored profile is not "empty": the page must not nag.
        if state.get("error"):
            body["filled"] = True
        self._send(200, body)

    def _user_profile_get(self):
        call = self._user_profile_call()
        if call is None:
            return
        state = USER_PROFILES.get(call[0].user)
        if state.get("error"):
            sys.stderr.write("[adapter] user profile of %r: %s\n" % (call[0].user, state["error"]))
        self._user_profile_answer(state, call[0].user)

    def _user_profile_snooze(self):
        call = self._user_profile_call()
        if call is None:
            return
        try:
            USER_PROFILES.snooze(call[0].user)
        except user_profile.ProfileInvalid:
            self._send(409, {"ok": False, "error": "profile_unreadable"})
            return
        except OSError as e:
            sys.stderr.write("[adapter] user profile reminder not written: %s\n" % e)
            self._send(503, {"ok": False, "error": "profile_unavailable"})
            return
        self._user_profile_answer(USER_PROFILES.get(call[0].user), call[0].user)

    def _user_profile_save(self):
        call = self._user_profile_call()
        if call is None:
            return
        caller, payload = call
        base = payload.get("base")
        if not isinstance(base, int) or isinstance(base, bool):
            self._send(400, {"ok": False, "error": "invalid_profile", "field": "base"})
            return
        try:
            state = USER_PROFILES.save(caller.user, payload.get("profile"), base)
        except user_profile.ProfileConflict:
            self._send(409, {"ok": False, "error": "profile_changed"})
            return
        except user_profile.ProfileInvalid as e:
            self._send(400, {"ok": False, "error": "invalid_profile", "field": e.field,
                             "detail": str(e)})
            return
        except OSError as e:
            sys.stderr.write("[adapter] user profile not written: %s\n" % e)
            self._send(503, {"ok": False, "error": "profile_unavailable"})
            return
        sys.stderr.write("[adapter] user profile saved by %r (revision %d)\n"
                         % (caller.user, state["revision"]))
        self._user_profile_answer(state, caller.user)

    def _auth_admin(self, action):
        """The user administration of this app for a ViVeSecBox user whose local
        account is an administrator here (the Office AI tile; the web channel
        has the login gate, the Matrix the tunnel gateway). Relayed to the auth
        service with the link key, as the mTLS channel's user; the auth service
        checks the admin role in this app."""
        if not (TWO_CHANNEL and LINK.enabled and self._is_mutual_tls()) \
                or action not in AUTH_ADMIN_ACTIONS:
            self._send(404, {"ok": False, "error": "not_found"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0 or length > MAX_AUTH_ADMIN_BODY or self.headers.get("Transfer-Encoding"):
            self._send(413 if length > MAX_AUTH_ADMIN_BODY else 400,
                       {"ok": False, "error": "bad_request"})
            return
        try:
            body = json.loads(self._unmark(self.rfile.read(length)).decode("utf-8")) \
                if length else {}
        except (ValueError, UnicodeDecodeError):
            body = None
        if not isinstance(body, dict):
            self._send(400, {"ok": False, "error": "bad_request"})
            return
        caller = self._authenticate_optional_drive()
        if caller is None:
            return
        if not caller.user:
            self._send(403, {"ok": False, "error": "identity not accepted"})
            return
        for name in AUTH_ADMIN_RESERVED:
            body.pop(name, None)
        status, answer = LINK.admin(action, caller.user, body, client=self.client_address[0])
        if status == 200 and action != "users" and action.startswith("users"):
            sys.stderr.write("[adapter] auth admin: %s by %r\n" % (action, caller.user))
        self._send(status, answer)

    # -- administration of a standalone box (E27 S7) -----------------------------
    def _admin_caller(self):
        """The administrator of this request, or None after the refusal.
        A standalone box, or a paired one with the rights of a local account
        (_local_rights: a caller of its web channel, or a ViVeSecBox user with
        its local account; the ViVeSecBox administers its own users); no drive
        is needed, the account must hold the admin role."""
        if INTEGRATION != integration.MODE_STANDALONE and not TWO_CHANNEL:
            self._send(404, {"ok": False, "error": "not available in this mode"})
            return None
        caller = self._authenticate_optional_drive()
        if caller is None:
            return None
        if INTEGRATION != integration.MODE_STANDALONE and not self._local_rights():
            self._send(404, {"ok": False, "error": "not available in this mode"})
            return None
        if ADMIN_PRINCIPAL not in self._app_access().principals:
            self._send(403, {"ok": False, "error": "forbidden"})
            return None
        return caller

    def _admin_reach(self, caller):
        """The paths an administrator may read documents from: anything on a
        standalone box; on a paired one only the caller's own drives (its local
        rooms and, once linked, its ViVeSecBox user's entitled drives; for a
        ViVeSecBox caller the drives of its request scope). The admin role of
        the local app never reaches the ViVeSecBox's other drives."""
        if INTEGRATION == integration.MODE_STANDALONE:
            return lambda path: True
        if caller.local:
            roots = set(_web_drives(caller))
        else:
            roots = set(_granted_drives(self.headers, caller.user, caller))
            raw_drive = self.headers.get("VVS-Drive")
            if raw_drive:
                try:
                    active = corpus.norm(corpus.decode_vvs_drive(raw_drive))
                    corpus.corpus_id_of_drive(active)
                    roots.add(active)
                except ValueError:
                    pass
        return lambda path: corpus.drive_root_of_path(path) in roots

    def _admin_event(self, action, caller, path, **detail):
        sys.stderr.write("[adapter] admin: %s %s by %r\n" % (action, path, caller.user))
        STORE.event(action, caller.user, path, **detail)

    def _admin_update(self, _query=""):
        """What the host updater offers and does (E07 updates.py)."""
        if self._admin_caller() is None:
            return
        self._send(200, {"ok": True, "enabled": UPDATES.enabled,
                         "update": UPDATES.state() if UPDATES.enabled else None})

    def _admin_update_request(self, action):
        caller = self._admin_caller()
        if caller is None:
            return
        payload = self._read_json()
        payload = payload if isinstance(payload, dict) else {}
        if action in ("install", "rollback") and POWER.draining():
            self._send(409, {"ok": False, "error": "box_shutting_down"})
            return
        try:
            body = UPDATES.request(action, caller.user, version=payload.get("version"),
                                   restore_data=payload.get("restore_data") is True)
        except updates.UpdateRefused as e:
            self._send(e.status, {"ok": False, "error": e.code})
            return
        except OSError as e:
            sys.stderr.write("[adapter] update request not written: %s\n" % e)
            self._send(503, {"ok": False, "error": "updates_unavailable"})
            return
        self._admin_event("update_" + action, caller, body.get("version") or "-",
                          restore_data=body.get("restore_data", False))
        self._send(202, {"ok": True, "request": body, "update": UPDATES.state()})

    def _admin_update_install(self):
        self._admin_update_request("install")

    def _admin_update_rollback(self):
        self._admin_update_request("rollback")

    def _admin_update_check(self):
        self._admin_update_request("check")

    def _admin_update_license(self):
        upload = self._json_upload(UPDATES.enabled, "updates_unavailable", 256 * 1024)
        if upload is None:
            return
        caller, raw, _name = upload
        try:
            body = UPDATES.request("license", caller.user, license_bytes=raw)
        except updates.UpdateRefused as e:
            self._send(e.status, {"ok": False, "error": e.code})
            return
        except OSError:
            self._send(503, {"ok": False, "error": "updates_unavailable"})
            return
        self._admin_event("update_license", caller, "-")
        self._send(202, {"ok": True, "request": body, "update": UPDATES.state()})

    def _admin_clamav(self, _query=""):
        """Virus definitions: the host's state, the uploaded files, what may be asked (Y1)."""
        if self._admin_caller() is None:
            return
        self._send(200, dict(CLAMAV_DEFS.state(), ok=True))

    def _clamav_refused(self, e):
        self._send(e.status, dict(e.detail, ok=False, error=e.code))

    def _admin_clamav_upload(self):
        caller = self._admin_caller()
        if caller is None:
            return
        payload = self._read_json_within(clamav_defs.BODY_MAX)
        if payload is None:
            return
        payload = payload if isinstance(payload, dict) else {}
        data = clamav_defs.decode_chunk(payload.get("data"))
        if data is None:
            self._send(400, {"ok": False, "error": "invalid_chunk"})
            return
        try:
            entry = CLAMAV_DEFS.upload(payload.get("name"), payload.get("offset"), payload.get("total"), data)
        except clamav_defs.DefsRefused as e:
            self._clamav_refused(e)
            return
        except OSError as e:
            sys.stderr.write("[adapter] clamav upload not written: %s\n" % e)
            self._send(503, {"ok": False, "error": "defs_unavailable"})
            return
        if entry["complete"]:
            self._admin_event("clamav_upload", caller, entry["name"], version=entry["version"], size=entry["size"])
        self._send(200, {"ok": True, "upload": entry})

    def _admin_clamav_discard(self):
        caller = self._admin_caller()
        if caller is None:
            return
        self._read_json()
        try:
            CLAMAV_DEFS.discard()
        except clamav_defs.DefsRefused as e:
            self._clamav_refused(e)
            return
        except OSError as e:
            sys.stderr.write("[adapter] clamav uploads not removed: %s\n" % e)
            self._send(503, {"ok": False, "error": "defs_unavailable"})
            return
        self._admin_event("clamav_discard", caller, "-")
        self._send(200, dict(CLAMAV_DEFS.state(), ok=True))

    def _admin_clamav_request(self, action):
        caller = self._admin_caller()
        if caller is None:
            return
        self._read_json()
        try:
            body = CLAMAV_DEFS.request(action, caller.user)
        except clamav_defs.DefsRefused as e:
            self._clamav_refused(e)
            return
        except OSError as e:
            sys.stderr.write("[adapter] clamav request not written: %s\n" % e)
            self._send(503, {"ok": False, "error": "defs_unavailable"})
            return
        self._admin_event("clamav_" + ("download" if action == "download" else "install"), caller, "-")
        self._send(202, dict(CLAMAV_DEFS.state(), ok=True, request=body))

    def _admin_clamav_download(self):
        self._admin_clamav_request("download")

    def _admin_clamav_install(self):
        self._admin_clamav_request("upload")

    def _power_view(self):
        update = UPDATES.state() if UPDATES.enabled else None
        view = POWER.view(update)
        view["by"] = PEOPLE.display(view.get("by"))
        if isinstance(view.get("last"), dict):
            view["last"] = dict(view["last"], by=PEOPLE.display(view["last"].get("by")))
        running, queued = _power_job_counts()
        view["jobs"] = {"running": running, "queued": queued}
        return view

    def _admin_power(self, _query=""):
        """The machine's status and its shutdown (E70 box_power.py)."""
        if self._admin_caller() is None:
            return
        if not POWER.enabled:
            self._send(200, {"ok": True, "enabled": False})
            return
        self._send(200, dict(self._power_view(), ok=True, enabled=True))

    def _admin_power_request(self):
        caller = self._admin_caller()
        if caller is None:
            return
        payload = self._read_json()
        payload = payload if isinstance(payload, dict) else {}
        action, mode = payload.get("action"), payload.get("mode")
        try:
            body = POWER.request(action, caller.user, mode=mode,
                                 update_state=UPDATES.state() if UPDATES.enabled else None)
        except box_power.PowerRefused as e:
            self._send(e.status, {"ok": False, "error": e.code})
            return
        except OSError as e:
            sys.stderr.write("[adapter] power request not written: %s\n" % e)
            self._send(503, {"ok": False, "error": "power_unavailable"})
            return
        self._admin_event("power_" + body["action"], caller, body.get("mode") or "-")
        self._send(202, dict(self._power_view(), ok=True, enabled=True, request=body))

    def _admin_timezone(self, _query=""):
        """The machine's zone, whether an administrator confirmed it, the zones the host accepts (AI26)."""
        if self._admin_caller() is None:
            return
        self._send(200, dict(BOX_TIMEZONE.view(), ok=True))

    def _admin_timezone_set(self):
        caller = self._admin_caller()
        if caller is None:
            return
        payload = self._read_json()
        payload = payload if isinstance(payload, dict) else {}
        if POWER.draining():
            self._send(409, {"ok": False, "error": "box_shutting_down"})
            return
        try:
            body = BOX_TIMEZONE.request(payload.get("zone"), caller.user)
        except box_timezone.ZoneRefused as e:
            self._send(e.status, {"ok": False, "error": e.code})
            return
        except OSError as e:
            sys.stderr.write("[adapter] time zone request not written: %s\n" % e)
            self._send(503, {"ok": False, "error": "timezone_unavailable"})
            return
        self._admin_event("timezone_set", caller, body["zone"])
        self._send(202, dict(BOX_TIMEZONE.view(), ok=True, request=body))

    def _admin_system(self, _query=""):
        """Virus scanner and definitions, the rules file, the box time."""
        if self._admin_caller() is None:
            return
        now = time.time()
        scanner = {"reachable": False, "engine": None, "database": None,
                   "database_time": None, "age_days": None, "stale": False}
        try:
            scanner.update(clamd.parse_version(CLAMD.version()))
            scanner["reachable"] = True
        except clamd.ScanUnavailable:
            pass
        if scanner["database_time"]:
            scanner["age_days"] = round(max(0.0, now - scanner["database_time"]) / 86400.0, 1)
            scanner["stale"] = scanner["age_days"] > CLAMAV_MAX_AGE_DAYS
        self._send(200, {"ok": True, "now": now, "scan": UPLOAD_SCAN, "clamd": scanner,
                         "max_age_days": CLAMAV_MAX_AGE_DAYS, "store": STORE.enabled,
                         "timezone": BOX_TIMEZONE.summary(),
                         "acl": dict(ACL.settings(), configured=bool(ACL.rules_path))})

    def _admin_rooms(self, _query=""):
        """Every room: on disk (the store) and/or in the index (a corpus synced
        before standalone mode), with its number of indexed files."""
        if self._admin_caller() is None:
            return
        rooms = {}

        def entry(root):
            return rooms.setdefault(root, {"path": root, "name": root.rsplit("/", 1)[-1],
                                           "stored": False, "indexed": False, "files": 0})

        if STORE.enabled:
            for root in STORE.rooms():
                entry(root)["stored"] = True
        prefix = corpus.norm(corpus.DRIVE_PREFIX if INTEGRATION == integration.MODE_STANDALONE
                             else STORE.prefix)
        for path in MIRROR.paths_under(prefix):
            root = corpus.drive_root_of_path(path)
            if root is not None:
                entry(root)["indexed"] = True
        for meta in MIRROR.files():
            root = corpus.drive_root_of_path(meta.get("path") or "")
            if root in rooms:
                rooms[root]["files"] += 1
        self._send(200, {"ok": True, "prefix": prefix, "store": STORE.enabled,
                         "rooms": [rooms[root] for root in sorted(rooms)]})

    def _admin_room_create(self):
        caller = self._admin_caller()
        if caller is None or self._locked_guard():
            return
        if not STORE.enabled:
            self._send(503, {"ok": False, "error": "store_disabled"})
            return
        payload = self._read_json()
        name = payload.get("name") if isinstance(payload, dict) else None
        if not isinstance(name, str):
            self._send(400, {"ok": False, "error": "invalid_path"})
            return
        root = STORE.prefix + "/" + drivestore.check_segment(name)
        if MIRROR.get(root) is not None or MIRROR.paths_under(root):
            self._send(409, {"ok": False, "error": "exists"})
            return
        root = STORE.create_room(name)
        indexed = True
        try:
            _store_index_dir(root)
        except Exception as e:  # noqa: BLE001 - the first upload indexes the folder again
            indexed = False
            sys.stderr.write("[adapter] room %s not indexed yet: %s\n" % (root, e))
        self._admin_event("room_create", caller, root)
        self._send(200, {"ok": True, "room": {"path": root, "name": root.rsplit("/", 1)[-1],
                                              "stored": True, "indexed": indexed, "files": 0}})

    def _admin_room_delete(self):
        """Delete an EMPTY room (folders at most): from the index, the disk and
        the rules file. A room with files is refused; delete them first."""
        caller = self._admin_caller()
        if caller is None or self._locked_guard():
            return
        payload = self._read_json()
        raw = payload.get("path") if isinstance(payload, dict) else None
        root = STORE.canonical(raw if isinstance(raw, str) else "")
        if not STORE.is_room_root(root):
            self._send(400, {"ok": False, "error": "not_a_room"})
            return
        known = STORE.kind(root) is not None or MIRROR.paths_under(root)
        if not known:
            self._send(404, {"ok": False, "error": "not-found"})
            return
        if any((MIRROR.get(path) or {}).get("file") for path in MIRROR.paths_under(root)) \
                or any(STORE.kind(path) == "file" for path in STORE.walk(root)):
            self._send(409, {"ok": False, "error": "not_empty"})
            return
        if any(r["path"] == root or r["path"].startswith(root + "/")
               for r in STORE.records() if r.get("status") not in drivestore.FINAL):
            self._send(409, {"ok": False, "error": "busy"})
            return
        _store_unindex(root)
        STORE.remove_room(root)
        removed_rules = 0
        if ACL.rules_path:
            with _ACL_RULES_LOCK:
                raw, version = acl_admin.read(ACL.rules_path)
                data, error = acl_admin.decode(raw)
                if raw is not None and error is None:
                    kept = acl_admin.without_tree(data, root)
                    removed_rules = len(data.get("paths") or {}) - len(kept["paths"])
                    if removed_rules:
                        try:
                            acl_admin.write(ACL.rules_path, kept, version)
                        except (acl_admin.RulesConflict, OSError) as e:
                            removed_rules = 0
                            sys.stderr.write("[adapter] rules of the deleted room %s kept: %s\n"
                                             % (root, e))
            if removed_rules:
                ACL.reload()
        self._admin_event("room_delete", caller, root, rules=removed_rules or None)
        self._send(200, {"ok": True, "path": root, "rules_removed": removed_rules})

    def _admin_acl_get(self, _query=""):
        if self._admin_caller() is None:
            return
        info = {"ok": True, "configured": bool(ACL.rules_path), "levels": list(acl.LEVELS),
                "settings": ACL.settings()}
        if ACL.rules_path:
            try:
                raw, version = acl_admin.read(ACL.rules_path)
            except OSError as e:
                sys.stderr.write("[adapter] rules file unreadable: %s\n" % e)
                self._send(503, {"ok": False, "error": "rules_unreadable"})
                return
            rules, error = acl_admin.decode(raw)
            if rules is not None and INTEGRATION != integration.MODE_STANDALONE:
                # Paired: the rules of the ViVeSecBox's drives and its users'
                # clearances are not the local administrator's to read.
                paths = rules.get("paths") if isinstance(rules.get("paths"), dict) else {}
                rules = dict({k: v for k, v in rules.items() if k not in ("paths", "clearance")},
                             paths={p: n for p, n in paths.items() if corpus.is_local(p)})
            info.update(exists=raw is not None, version=version, rules=rules, error=error)
        self._send(200, info)

    def _admin_acl_save(self):
        """Validate and write the rules file; the policy reads it at once and
        the RAG copy follows in the background."""
        caller = self._admin_caller()
        if caller is None:
            return
        if INTEGRATION != integration.MODE_STANDALONE:
            # The rules span the ViVeSecBox's drives too: a local administrator
            # must not change who reads them.
            self._send(409, {"ok": False, "error": "rules_managed_by_vivesecbox"})
            return
        if not ACL.rules_path:
            self._send(409, {"ok": False, "error": "rules_not_configured"})
            return
        payload = self._read_json()
        if not isinstance(payload, dict):
            raise ValueError("expected a JSON object")
        try:
            rules = acl_admin.validate(payload.get("rules"), corpus.DRIVE_PREFIX)
        except acl_admin.RulesInvalid as e:
            self._send(400, {"ok": False, "error": "invalid_rules", "message": str(e)[:500]})
            return
        with _ACL_RULES_LOCK:
            try:
                version = acl_admin.write(ACL.rules_path, rules, payload.get("base"))
            except acl_admin.RulesConflict:
                self._send(409, {"ok": False, "error": "rules_changed"})
                return
            except OSError as e:
                sys.stderr.write("[adapter] rules file not written: %s\n" % e)
                self._send(503, {"ok": False, "error": "rules_unwritable"})
                return
        ACL.reload()
        _acl_resync_needed()
        threading.Thread(target=_acl_resync_now, name="acl-resync", daemon=True).start()
        self._admin_event("acl_update", caller, corpus.norm(corpus.DRIVE_PREFIX),
                          rules=len(rules["paths"]))
        self._send(200, {"ok": True, "version": version, "rules": rules,
                         "settings": ACL.settings()})

    # -- the calendar of working days (F2, workcalendar.py) ----------------------
    def _workcalendar_view(self):
        data, meta = WORK_CALENDAR.read()
        calendar_ = workcalendar.current()
        return {"ok": True, "configured": WORK_CALENDAR.enabled(),
                "updated": meta.get("updated"), "updated_by": meta.get("updated_by"),
                "admin": data, "timezone": BOX_TZ_NAME,
                "years": [calendar_.year_view(year) for year in calendar_.years()]}

    def _admin_workcalendar(self, _query=""):
        """The rest days and working days the schedules use: per year the status of
        the kit's data (`verified`, `unverified`, `computed`), its source, the rest days
        on weekdays and the working weekend days, and the administrator's own days."""
        if self._admin_caller() is None:
            return
        self._send(200, self._workcalendar_view())

    def _admin_workcalendar_save(self):
        """Replace the administrator's days: {years: {"2028": {holidays: [dates],
        workdays: [dates]}}}; an empty `years` removes them. Invalid data is refused
        whole, never half saved."""
        caller = self._admin_caller()
        if caller is None:
            return
        if not WORK_CALENDAR.enabled():
            self._send(409, {"ok": False, "error": "workcalendar_not_configured"})
            return
        payload = self._read_json()
        try:
            data = workcalendar.validate_admin(payload)
        except workcalendar.AdminDataError as e:
            self._send(400, {"ok": False, "error": "invalid_workcalendar", "field": e.field,
                             "message": str(e)[:300]})
            return
        try:
            WORK_CALENDAR.write(data, caller.user, time.time())
        except OSError as e:
            sys.stderr.write("[adapter] work calendar not written: %s\n" % e)
            self._send(503, {"ok": False, "error": "workcalendar_unwritable"})
            return
        workcalendar.reload(WORK_CALENDAR)
        moved = _schedule_recalculate()
        self._admin_event("workcalendar_update", caller, corpus.norm(corpus.DRIVE_PREFIX),
                          years=len(data["years"]))
        view = self._workcalendar_view()
        view["schedules_moved"] = moved
        self._send(200, view)

    # -- every schedule of the box (the administrator) -----------------------------
    @staticmethod
    def _admin_schedule_view(record):
        view = _schedule_view(record)
        last = record.get("last") or {}
        return {"schedule_id": view["schedule_id"], "owner": record.get("user"),
                "owner_name": PEOPLE.name_of(record.get("user")),
                "drive": record.get("drive"), "kind": view["kind"], "title": view["title"],
                "recurrence": view["recurrence"], "state": view["state"],
                "paused_reason": view["paused_reason"], "paused_by": view["paused_by"],
                "ended_reason": view["ended_reason"], "next_due": view["next_due"],
                "next_due_local": view["next_due_local"], "runs": view["runs"],
                "target": view["target"], "created": view["created"],
                "last": {"outcome": last.get("outcome"), "reason": last.get("reason"),
                         "at": last.get("at"), "due": last.get("due"),
                         "at_local": recurrence.local_text(last["at"], BOX_TZ)
                         if isinstance(last.get("at"), (int, float)) else None}
                if last else None}

    def _admin_schedules(self, _query=""):
        """Every schedule of this app (owner, next run, state, last outcome)."""
        if self._admin_caller() is None:
            return
        self._send(200, {"ok": True, "enabled": _schedule_on(), "timezone": BOX_TZ_NAME,
                         "schedules": [self._admin_schedule_view(record)
                                       for record in SCHEDULES.all()]})

    def _admin_schedule_state(self, state):
        """Pause or resume any schedule: {schedule_id}. An administrator's pause holds
        against its owner (`paused_by_admin`); a resume takes the next deadline from
        now, and the run checks its owner's rights as always. Audited in the file
        store's event log and the query log."""
        caller = self._admin_caller()
        if caller is None:
            return
        payload = self._read_json()
        payload = payload if isinstance(payload, dict) else {}
        with _SCHEDULE_LOCK:
            record = SCHEDULES.find(str(payload.get("schedule_id") or ""))
            if record is None:
                self._send(404, {"ok": False, "error": "unknown schedule_id"})
                return
            current = record.get("state")
            if state == task_schedule.STATE_PAUSED:
                if current != task_schedule.STATE_ACTIVE:
                    self._send(409, {"ok": False, "error": "not_active", "state": current})
                    return
                changes = {"state": state, "paused_reason": "admin", "paused_by": caller.user,
                           "paused_at": time.time()}
            else:
                if current != task_schedule.STATE_PAUSED:
                    self._send(409, {"ok": False, "error": "not_paused", "state": current})
                    return
                due = recurrence.next_due(record["recurrence"], time.time(), BOX_TZ,
                                          runs=int(record.get("runs") or 0))
                if due is None:
                    self._send(409, {"ok": False, "error": "ended"})
                    return
                changes = {"state": state, "paused_reason": None, "paused_by": None,
                           "paused_at": None, "retry_reason": None, "retry_at": None,
                           "next_due": due}
            request = record.get("request") or {}
            if not _log_query(caller.user, record["drive"],
                              scope.rebuild(record["drive"], request.get("scope_drives")),
                              "admin:schedule:" + ("pause" if state == task_schedule.STATE_PAUSED
                                                   else "resume"),
                              {}, record.get("title") or "",
                              {"ok": True, "schedule_id": record["schedule_id"],
                               "owner": record.get("user"), "state": state},
                              access=self._access()):
                self._send(503, {"ok": False, "error": "query log unavailable"})
                return
            updated = SCHEDULES.update(record["user"], record["drive"], record["schedule_id"],
                                       **changes)
        self._admin_event("schedule_" + ("pause" if state == task_schedule.STATE_PAUSED
                                         else "resume"),
                          caller, corpus.norm(record.get("drive") or ""),
                          schedule=record["schedule_id"], owner=record.get("user"))
        self._send(200, {"ok": True, "schedule": self._admin_schedule_view(updated or record)})

    def _admin_schedule_pause(self):
        self._admin_schedule_state(task_schedule.STATE_PAUSED)

    def _admin_schedule_resume(self):
        self._admin_schedule_state(task_schedule.STATE_ACTIVE)

    def _admin_events(self, query=""):
        """The newest entries of the file store's event log (uploads, scans,
        deletes, room and permission changes)."""
        if self._admin_caller() is None:
            return
        params = urllib.parse.parse_qs(query or "")
        try:
            limit = int((params.get("limit") or ["200"])[0])
        except ValueError:
            limit = 200
        events = _named_events(STORE.tail_events(limit) if STORE.enabled else [])
        self._send(200, {"ok": True, "events": events})

    def _admin_events_post(self):
        """The same, with the limit in the body (`{limit}`): the tile drops a GET's
        query string."""
        if self._admin_caller() is None:
            return
        payload = self._read_json()
        try:
            limit = int(payload.get("limit") or 200) if isinstance(payload, dict) else 200
        except (TypeError, ValueError):
            limit = 200
        events = _named_events(STORE.tail_events(limit) if STORE.enabled else [])
        self._send(200, {"ok": True, "events": events})

    # -- organisation templates (E18, templates.py) ------------------------------
    def _templates_view(self):
        state = TEMPLATES.state()
        return {"ok": True, "configured": TEMPLATES.configured, "error": state.get("error"),
                "docx": state["docx"], "xlsx_layout": state["xlsx_layout"],
                "scan": UPLOAD_SCAN,
                "columns": [{"id": col, "labels": investigation_export.TEXT["columns"][col]}
                            for col in investigation_export.COLUMNS],
                "required": list(investigation_export.REQUIRED),
                "limits": {"max_bytes": templates.MAX_UPLOAD_BYTES,
                           "max_columns": investigation_export.MAX_LAYOUT_COLUMNS,
                           "max_label": investigation_export.MAX_LABEL}}

    def _template_refusal(self, error):
        status = {"templates_not_configured": 409, "too_large": 413}.get(error.code, 422)
        self._send(status, {"ok": False, "error": error.code, "message": error.detail})

    def _template_upload(self):
        """(administrator, raw body) of a template upload, or None after the
        refusal. The body must announce its length and stay within the limit."""
        caller = self._admin_caller()
        if caller is None:
            self.close_connection = True
            return None
        if not TEMPLATES.configured:
            self._refuse_upload(409, {"ok": False, "error": "templates_not_configured"})
            return None
        try:
            length = int(self.headers.get("Content-Length") or "")
        except ValueError:
            length = -1
        if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower() or length < 0:
            self.close_connection = True
            self._send(411, {"ok": False, "error": "length_required"})
            return None
        if length > templates.MAX_UPLOAD_BYTES:
            self._refuse_upload(413, {"ok": False, "error": "too_large"})
            return None
        raw = self.rfile.read(length) if length else b""
        if len(raw) != length or not raw:
            self.close_connection = True
            self._send(400, {"ok": False, "error": "incomplete"})
            return None
        return caller, raw

    def _template_scan(self, raw):
        """None when the upload may be kept, else (status, error): the file
        store's ADAPTER_UPLOAD_SCAN decides, as for any upload."""
        if UPLOAD_SCAN == drivestore.SCAN_OFF:
            return None
        try:
            result, _signature = CLAMD.scan_stream(io.BytesIO(raw))
        except clamd.ScanUnavailable:
            return (503, "scanner_unavailable") if UPLOAD_SCAN == drivestore.SCAN_REQUIRED \
                else None
        except clamd.ScanError:
            return (422, "scan_error") if UPLOAD_SCAN == drivestore.SCAN_REQUIRED else None
        return (422, "infected") if result == "infected" else None

    def _admin_templates(self, _query=""):
        if self._admin_caller() is None:
            return
        self._send(200, self._templates_view())

    def _admin_template_docx(self):
        """A Word file whose frame becomes a new version (not yet active)."""
        if self._json_request():
            # The ViVeSecBox tile relays no X- headers: the name comes in the body.
            upload = self._json_upload(TEMPLATES.configured, "templates_not_configured",
                                       templates.MAX_UPLOAD_BYTES)
            if upload is None:
                return
            caller, raw, name = upload
        else:
            upload = self._template_upload()
            if upload is None:
                return
            caller, raw = upload
            name = urllib.parse.unquote(self.headers.get("X-Template-Name") or "",
                                        errors="replace")
        refused = self._template_scan(raw)
        if refused:
            self._admin_event("template_rejected", caller, "templates/docx", reason=refused[1],
                              sha256=hashlib.sha256(raw).hexdigest())
            self._send(refused[0], {"ok": False, "error": refused[1]})
            return
        try:
            meta = TEMPLATES.add_docx(raw, name, _actor_label(caller))
        except templates.TemplateInvalid as e:
            self._admin_event("template_rejected", caller, "templates/docx", reason=e.code,
                              sha256=hashlib.sha256(raw).hexdigest())
            self._template_refusal(e)
            return
        except OSError as e:
            sys.stderr.write("[adapter] templates: not written: %s\n" % e)
            self._send(503, {"ok": False, "error": "templates_unwritable"})
            return
        self._admin_event("template_upload", caller, "templates/docx", version=meta["id"],
                          name=meta["name"], sha256=meta["sha256"],
                          notices=[n["code"] for n in meta["notices"]] or None)
        self._send(200, dict(self._templates_view(), version=meta))

    def _json_request(self):
        """A tile upload: JSON in the body. The ViVeSecBox frame socket may relay
        a JSON string body as text/plain; a raw upload is always octet-stream."""
        return (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower() \
            in ("application/json", "text/plain")

    def _read_json_within(self, limit):
        """The JSON object of a body of at most `limit` bytes (Content-Length
        or chunked), or None after the refusal: a larger body is not read."""
        if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
            reader, parts, total = _ChunkedReader(self.rfile), [], 0
            try:
                while True:
                    block = reader.read(65536)
                    if not block:
                        break
                    total += len(block)
                    if total > limit:
                        self.close_connection = True
                        self._send(413, {"ok": False, "error": "too_large"})
                        return None
                    parts.append(block)
            except ValueError:
                self.close_connection = True
                self._send(400, {"ok": False, "error": "incomplete"})
                return None
            raw = b"".join(parts)
        else:
            try:
                length = int(self.headers.get("Content-Length") or "")
            except ValueError:
                length = -1
            if length < 0:
                self.close_connection = True
                self._send(411, {"ok": False, "error": "length_required"})
                return None
            if length > limit:
                self._refuse_upload(413, {"ok": False, "error": "too_large"})
                return None
            raw = self.rfile.read(length) if length else b""
            if len(raw) != length:
                self.close_connection = True
                self._send(400, {"ok": False, "error": "incomplete"})
                return None
        raw = self._unmark(raw)
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else {}
        except (UnicodeDecodeError, ValueError):
            payload = None
        if not isinstance(payload, dict):
            self._send(400, {"ok": False, "error": "invalid_json"})
            return None
        return payload

    def _json_upload(self, configured, not_configured, max_bytes, payload_out=None):
        """(administrator, file bytes, name) of an upload sent as JSON
        {name, content_b64, ...} -- what passes the ViVeSecBox tile, which
        relays only Content-Type and Accept -- or None after the refusal.
        `payload_out` (a dict) receives the other fields."""
        caller = self._admin_caller()
        if caller is None:
            self.close_connection = True
            return None
        if not configured:
            self._refuse_upload(409, {"ok": False, "error": not_configured})
            return None
        payload = self._read_json_within(max_bytes * 4 // 3 + 64 * 1024)
        if payload is None:
            return None
        content = payload.get("content_b64")
        try:
            raw = base64.b64decode(content, validate=True) if isinstance(content, str) else b""
        except (binascii.Error, ValueError):
            raw = b""
        if not raw:
            self._send(400, {"ok": False, "error": "invalid_content"})
            return None
        if len(raw) > max_bytes:
            self._send(413, {"ok": False, "error": "too_large"})
            return None
        if payload_out is not None:
            payload_out.update(payload)
        name = payload.get("name")
        return caller, raw, name if isinstance(name, str) else ""

    def _admin_template_activate(self):
        caller = self._admin_caller()
        if caller is None:
            return
        version = self._read_json().get("id")
        if version is not None and not isinstance(version, str):
            raise ValueError("id must be a version id or null")
        try:
            TEMPLATES.activate_docx(version or None, caller.user)
        except templates.TemplateInvalid as e:
            self._template_refusal(e)
            return
        except KeyError:
            self._send(404, {"ok": False, "error": "not-found"})
            return
        except OSError as e:
            sys.stderr.write("[adapter] templates: not written: %s\n" % e)
            self._send(503, {"ok": False, "error": "templates_unwritable"})
            return
        self._admin_event("template_activate", caller, "templates/docx",
                          version=version or "built-in")
        self._send(200, self._templates_view())

    def _admin_template_preview(self):
        """A sample DOCX in a stored version's frame (default: the active one,
        the built-in look without one), for the administrator to check."""
        if self._admin_caller() is None:
            return
        payload = self._read_json()
        version, text, title = payload.get("id"), payload.get("text"), payload.get("title") or ""
        if version is not None and not isinstance(version, str):
            raise ValueError("id must be a version id or null")
        if not isinstance(text, str) or len(text) > 20000 or not isinstance(title, str):
            raise ValueError("text (at most 20000 characters) and title are expected")
        frame = TEMPLATES.docx_frame(version or None)
        if version and frame is None:
            self._send(404, {"ok": False, "error": "not-found"})
            return
        content, _ = docgen.render(text, "docx", title=title[:200], frame=frame,
                                   logo=_company_logo())
        self._send(200, {"ok": True, "name": "template-preview.docx",
                         "content_type": docgen.content_type("docx"), "size": len(content),
                         "content_b64": base64.b64encode(content).decode("ascii")})

    def _admin_template_xlsx_read(self):
        """The layout proposed from the header row of a sample spreadsheet.
        The file is only read here, never kept."""
        upload = self._template_upload()
        if upload is None:
            return
        try:
            headers = templates.read_xlsx_header(upload[1])
        except templates.TemplateInvalid as e:
            self._template_refusal(e)
            return
        self._send(200, {"ok": True, "columns": investigation_export.propose_layout(headers)})

    def _admin_template_xlsx(self):
        caller = self._admin_caller()
        if caller is None:
            return
        raw = self._read_json().get("columns")
        try:
            layout = None if raw is None else investigation_export.validate_layout(raw)
        except ValueError as e:
            self._send(400, {"ok": False, "error": "invalid_layout", "message": str(e)[:300]})
            return
        if not self._template_set(TEMPLATES.set_layout, layout, caller):
            return
        self._admin_event("template_layout", caller, "templates/xlsx",
                          columns=len(layout) if layout else "default")
        self._send(200, self._templates_view())

    def _template_set(self, setter, value, caller):
        try:
            setter(value, caller.user)
        except templates.TemplateInvalid as e:
            self._template_refusal(e)
            return False
        except OSError as e:
            sys.stderr.write("[adapter] templates: not written: %s\n" % e)
            self._send(503, {"ok": False, "error": "templates_unwritable"})
            return False
        return True

    # -- the template library (E32 S2, template_library.py) ----------------------
    # Every parameter travels in a JSON POST body: the ViVeSecBox tile relays
    # only Content-Type and Accept and drops a GET's query string.
    def _library_view(self):
        office = _office_agent_on()
        entries, error = [], None
        if TEMPLATE_LIBRARY.configured:
            try:
                entries = TEMPLATE_LIBRARY.entries()
            except template_library.LibraryError as e:
                error = e.code
        return {"ok": True, "configured": TEMPLATE_LIBRARY.configured, "error": error,
                # Office AI: no assignment, every template for every user (decision 12).
                "assignment": not office, "scan": UPLOAD_SCAN, "templates": entries,
                "extensions": list(template_library.EXTENSIONS),
                "limits": {"max_bytes": template_library.MAX_BYTES,
                           "max_templates": TEMPLATE_LIBRARY.max_templates,
                           "max_name": template_library.MAX_NAME,
                           "max_rooms": template_library.MAX_ROOMS}}

    def _library_refusal(self, error):
        code = "not_found" if error.code == "not_visible" else error.code
        status = {"library_not_configured": 409, "library_full": 409, "name_exists": 409,
                  "library_unreadable": 503, "not_found": 404, "too_large": 413,
                  "invalid_name": 400, "invalid_rooms": 400}.get(code, 422)
        self._send(status, {"ok": False, "error": code, "message": error.detail[:200]})

    def _admin_library_list(self):
        if self._admin_caller() is None:
            return
        self._read_json()
        self._send(200, self._library_view())

    def _admin_library_upload(self):
        """{name, content_b64, all_rooms?, rooms?}: a template kept in the
        library once clamd and the closed OOXML check let it through."""
        fields = {}
        upload = self._json_upload(TEMPLATE_LIBRARY.configured, "library_not_configured",
                                   template_library.MAX_BYTES, fields)
        if upload is None:
            return
        caller, raw, name = upload
        if _office_agent_on():
            all_rooms, rooms = True, []
        else:
            all_rooms = fields.get("all_rooms") is True
            rooms = fields.get("rooms") if fields.get("rooms") is not None else []
        sha256 = hashlib.sha256(raw).hexdigest()
        refused = self._template_scan(raw)
        if refused:
            self._admin_event("template_rejected", caller, "templates/library",
                              reason=refused[1], sha256=sha256)
            self._send(refused[0], {"ok": False, "error": refused[1]})
            return
        try:
            entry = TEMPLATE_LIBRARY.add(raw, name, _actor_label(caller), all_rooms, rooms)
        except template_library.LibraryError as e:
            self._admin_event("template_rejected", caller, "templates/library", reason=e.code,
                              sha256=sha256)
            self._library_refusal(e)
            return
        except OSError as e:
            sys.stderr.write("[adapter] template library: not written: %s\n" % e)
            self._send(503, {"ok": False, "error": "templates_unwritable"})
            return
        self._admin_event("template_upload", caller, "templates/library", template=entry["id"],
                          name=entry["name"], format=entry["format"], sha256=sha256,
                          notices=[n["code"] for n in entry["notices"]] or None,
                          all_rooms=entry["all_rooms"], rooms=entry["rooms"] or None)
        self._send(200, dict(self._library_view(), template=entry))

    def _library_change(self, event, work):
        """One change of an entry by the administrator of this request:
        `work(payload, user)` returns the entry; the answer is the library."""
        caller = self._admin_caller()
        if caller is None:
            return
        payload = self._read_json()
        if not isinstance(payload, dict):
            raise ValueError("expected a JSON object")
        if not isinstance(payload.get("id"), str):
            self._send(400, {"ok": False, "error": "invalid_id"})
            return
        try:
            entry = work(payload, caller.user)
        except template_library.LibraryError as e:
            self._library_refusal(e)
            return
        except OSError as e:
            sys.stderr.write("[adapter] template library: not written: %s\n" % e)
            self._send(503, {"ok": False, "error": "templates_unwritable"})
            return
        if entry is None:
            return
        self._admin_event(event, caller, "templates/library", template=entry["id"],
                          name=entry["name"], all_rooms=entry.get("all_rooms"),
                          rooms=entry.get("rooms") or None)
        self._send(200, dict(self._library_view(), template=entry))

    def _admin_library_rename(self):
        self._library_change("template_rename", lambda payload, user: TEMPLATE_LIBRARY.rename(
            payload["id"], payload.get("name"), user))

    def _admin_library_assign(self):
        """{id, all_rooms, rooms}: Matrix AI only; the Office AI has none."""
        def work(payload, user):
            if _office_agent_on():
                self._send(409, {"ok": False, "error": "assignment_off"})
                return None
            return TEMPLATE_LIBRARY.assign(payload["id"], payload.get("all_rooms") is True,
                                           payload.get("rooms"), user)
        self._library_change("template_assign", work)

    def _admin_library_delete(self):
        self._library_change("template_delete",
                             lambda payload, _user: TEMPLATE_LIBRARY.delete(payload["id"]))

    def _admin_library_default(self):
        """{id | null}: the presentation (pptx/potx) that is the instance's default
        slide master, or none (E32 S5)."""
        caller = self._admin_caller()
        if caller is None:
            return
        payload = self._read_json()
        if not isinstance(payload, dict):
            raise ValueError("expected a JSON object")
        template_id = payload.get("id")
        if template_id is not None and not isinstance(template_id, str):
            self._send(400, {"ok": False, "error": "invalid_id"})
            return
        try:
            entry = TEMPLATE_LIBRARY.set_default(template_id, caller.user)
        except template_library.LibraryError as e:
            self._library_refusal(e)
            return
        except OSError as e:
            sys.stderr.write("[adapter] template library: not written: %s\n" % e)
            self._send(503, {"ok": False, "error": "templates_unwritable"})
            return
        self._admin_event("template_default", caller, "templates/library",
                          template=(entry or {}).get("id"), name=(entry or {}).get("name"))
        self._send(200, dict(self._library_view(), template=entry))

    def _default_master(self, user, drive):
        """The package of the default slide master the caller sees, or None: the
        built-in look (template_library.default_master)."""
        try:
            current = _resolve_scope(self.headers, user, drive, self._caller)
            rooms = library_rooms(current.drive_roots, self._access())
            found = TEMPLATE_LIBRARY.default_master(rooms)
        except Exception as e:  # noqa: BLE001 -- a save never fails for the look of its slides
            sys.stderr.write("[adapter] default slide master not used: %s\n" % e)
            return None
        return found[1] if found else None

    def _library_list(self):
        """{drives?}: the library templates the caller may choose, decided
        here: the Office AI shows all of them, the Matrix AI those assigned to
        a room of the caller's scope (or to every room); `drives` may only
        narrow the scope."""
        vvs = self._read_vvs(need_drive=False)
        if vvs is None:
            return
        user, drive = vvs
        payload = self._read_json()
        payload = payload if isinstance(payload, dict) else {}
        if not TEMPLATE_LIBRARY.configured:
            self._send(200, {"ok": True, "configured": False, "templates": []})
            return
        if _office_agent_on() or _no_drive(drive):
            drives = []
        else:
            req_scope = self._scope_for(user, drive, payload)
            if req_scope is None:
                return
            drives = req_scope.drive_roots
        try:
            entries = TEMPLATE_LIBRARY.listing(library_rooms(drives, self._access()))
        except template_library.LibraryError as e:
            self._library_refusal(e)
            return
        self._send(200, {"ok": True, "configured": True,
                         "templates": [template_library.public(e) for e in entries]})

    # -- company profile (E12, company_profile.py) --------------------------------
    def _company_view(self):
        state = COMPANY.state()
        return {"ok": True, "configured": COMPANY.configured, "shared": COMPANY.shared,
                "error": state.get("error"),
                "revision": state["revision"], "facts": state["facts"],
                "schema": company_profile.schema(), "states": list(company_profile.STATES),
                "levels": list(acl.LEVELS),
                "default_classification": acl.level_name(ACL.default_classification),
                "extraction": COMPANY_READER.status(),
                "limits": {"max_label": company_profile.MAX_LABEL,
                           "max_value": company_profile.MAX_VALUE,
                           "max_documents": company_extract.MAX_DOCUMENTS},
                "logo": self._logo_meta(),
                # AB8: whether a question or a task of this app needs a case reference.
                "case_ref_required": _purpose()["mode"] == "required",
                "case_ref_mode": _purpose()["mode"],
                "logo_limits": {"max_bytes": company_logo.MAX_BYTES,
                                "max_side": company_logo.MAX_SIDE,
                                "max_pixels": company_logo.MAX_PIXELS,
                                "formats": list(company_logo.FORMATS)}}

    @staticmethod
    def _logo_meta():
        logo = _company_logo()
        return logo.meta() if logo is not None else None

    # -- the organisation's logo (R-A2, company_logo.py) ------------------------------
    def _admin_company_logo(self):
        """{content_b64}: a PNG or JPEG that, once clamd and the image check let it
        through, is the organisation's logo in the built-in look of every file."""
        upload = self._json_upload(COMPANY.configured, "templates_not_configured",
                                   company_logo.MAX_BYTES)
        if upload is None:
            return
        caller, raw, _name = upload
        sha256 = hashlib.sha256(raw).hexdigest()
        refused = self._template_scan(raw)
        if refused:
            self._admin_event("company_logo_rejected", caller, "company/logo",
                              reason=refused[1], sha256=sha256)
            self._send(refused[0], {"ok": False, "error": refused[1]})
            return
        try:
            logo = COMPANY.set_logo(raw)
        except company_logo.LogoInvalid as e:
            self._admin_event("company_logo_rejected", caller, "company/logo", reason=e.code,
                              sha256=sha256)
            self._send(413 if e.code == "too_large" else 422,
                       {"ok": False, "error": e.code, "message": e.detail[:200]})
            return
        except templates.TemplateInvalid as e:
            self._template_refusal(e)
            return
        except OSError as e:
            sys.stderr.write("[adapter] company logo: not written: %s\n" % e)
            self._send(503, {"ok": False, "error": "templates_unwritable"})
            return
        self._admin_event("company_logo", caller, "company/logo", format=logo.format,
                          sha256=logo.sha256, width=logo.width, height=logo.height)
        self._send(200, self._company_view())

    def _admin_company_logo_delete(self):
        caller = self._admin_caller()
        if caller is None:
            return
        self._read_json()
        try:
            removed = COMPANY.delete_logo()
        except OSError as e:
            sys.stderr.write("[adapter] company logo: not removed: %s\n" % e)
            self._send(503, {"ok": False, "error": "templates_unwritable"})
            return
        if removed:
            self._admin_event("company_logo_delete", caller, "company/logo")
        self._send(200, self._company_view())

    # -- what every user reads of the profile (R-A2) -------------------------------------
    def _company_user_call(self):
        caller = self._authenticate_optional_drive()
        if caller is None:
            return None
        if not caller.user:
            self._send(403, {"ok": False, "error": "identity not accepted"})
            return None
        self._read_json()
        return caller

    def _company_read(self):
        """{}: the effective facts the caller may see (up to their clearance), the
        logo's description, and whether the caller administers the profile."""
        if self._company_user_call() is None:
            return
        editable = (INTEGRATION == integration.MODE_STANDALONE
                    or (TWO_CHANNEL and self._local_rights())) \
            and ADMIN_PRINCIPAL in self._app_access().principals
        self._send(200, {"ok": True, "configured": COMPANY.configured,
                         "facts": company_profile.visible_facts(
                             COMPANY.facts(), _clearance_of(self._access())),
                         "schema": company_profile.schema(), "logo": self._logo_meta(),
                         "editable": editable})

    def _company_logo_read(self):
        """{}: the logo itself (it is in every file the box writes anyway)."""
        if self._company_user_call() is None:
            return
        logo = _company_logo()
        if logo is None:
            self._send(404, {"ok": False, "error": "no_logo"})
            return
        self._send(200, {"ok": True, "content_type": logo.content_type,
                         "sha256": logo.sha256,
                         "content_b64": base64.b64encode(logo.data).decode("ascii")})

    def _company_change(self, work, event, **detail):
        """Run one change of the profile for the administrator of this request
        and answer with the profile; None after a refusal."""
        caller = self._admin_caller()
        if caller is None:
            return
        payload = self._read_json()
        if not isinstance(payload, dict):
            raise ValueError("expected a JSON object")
        base = payload.get("base")
        if not isinstance(base, int) or isinstance(base, bool):
            self._send(400, {"ok": False, "error": "invalid_profile",
                             "message": "base (the revision read) is required"})
            return
        try:
            fact_id = work(payload, _actor_label(caller), base)
        except company_profile.ProfileConflict:
            self._send(409, {"ok": False, "error": "profile_changed"})
            return
        except KeyError:
            self._send(404, {"ok": False, "error": "not-found"})
            return
        except company_profile.ProfileInvalid as e:
            self._send(400, {"ok": False, "error": "invalid_profile", "message": str(e)[:300]})
            return
        except templates.TemplateInvalid as e:
            self._template_refusal(e)
            return
        except OSError as e:
            sys.stderr.write("[adapter] company profile: not written: %s\n" % e)
            self._send(503, {"ok": False, "error": "templates_unwritable"})
            return
        if isinstance(fact_id, tuple):
            fact_id, extra = fact_id
            detail = dict(detail, **extra)
        self._admin_event(event, caller, "company", fact=fact_id, **detail)
        self._send(200, self._company_view())

    def _admin_company(self, _query=""):
        if self._admin_caller() is None:
            return
        _take_over_card()
        self._send(200, self._company_view())

    # -- questions from the documents (E34 F5, doc_questions.py) ------------------
    def _admin_question_drives(self, caller):
        """The drives (rooms) this administrator may reach that hold documents or
        generated questions."""
        reach = self._admin_reach(caller)
        roots = set(DOC_QUESTIONS.drives())
        for prefix in corpus.prefixes():
            roots.update(corpus.norm(entry.get("path") or "")
                         for entry in MIRROR.get_children(prefix) if not entry.get("file"))
        return sorted(r for r in roots if r and corpus.drive_root_of_path(r) == r and reach(r))

    def _admin_questions_list(self):
        """Every generated question of the reachable drives, hidden ones too. A
        question's text is shown only while every document it was drawn from is
        indexed and visible to this administrator; else it is `withheld`."""
        caller = self._admin_caller()
        if caller is None:
            return
        reach, check = self._admin_reach(caller), _visible(self._access())
        drives = []
        for root in self._admin_question_drives(caller):
            record = DOC_QUESTIONS.get(root) or {}
            hidden = set(record.get("hidden") or ())
            items = []
            for q in record.get("questions") or []:
                shown = all(reach(p) and MIRROR.get(p) is not None and check(p)
                            and "/~protected/" not in p for p in q.get("sources") or ())
                items.append({"id": q["id"], "hidden": q["id"] in hidden,
                              "sources": len(q.get("sources") or ()),
                              "withheld": not shown, "text": q["text"] if shown else None})
            drives.append({"drive": root, "name": root.rsplit("/", 1)[-1],
                           "status": record.get("status") or "none",
                           "generated_at": record.get("generated_at"),
                           "error": record.get("error"),
                           "pending": DOC_QUESTIONS_DUE.busy(root), "questions": items})
        self._send(200, {"ok": True, "enabled": DOC_QUESTIONS_SETTINGS["enabled"],
                         "quiet_seconds": DOC_QUESTIONS_SETTINGS["quiet_seconds"],
                         "drives": drives})

    def _admin_question_drive(self, caller, payload):
        """The drive a hide or regenerate names, if this administrator reaches it."""
        drive = corpus.norm(str(payload.get("drive") or "").strip())
        if not drive or drive not in self._admin_question_drives(caller):
            self._send(404, {"ok": False, "error": "unknown drive"})
            return None
        return drive

    def _admin_questions_hide(self):
        caller = self._admin_caller()
        if caller is None:
            return
        payload = self._read_json()
        drive = self._admin_question_drive(caller, payload)
        if drive is None:
            return
        hidden = payload.get("hidden", True)
        if not isinstance(hidden, bool):
            self._send(400, {"ok": False, "error": "hidden must be true or false"})
            return
        if not DOC_QUESTIONS.set_hidden(drive, str(payload.get("id") or ""), hidden):
            self._send(404, {"ok": False, "error": "unknown question"})
            return
        self._admin_event("questions_hide" if hidden else "questions_show", caller, drive,
                          question=str(payload.get("id")))
        self._send(200, {"ok": True})

    def _admin_questions_regenerate(self):
        """One drive's questions made again now (without the quiet period)."""
        caller = self._admin_caller()
        if caller is None:
            return
        if not DOC_QUESTIONS_SETTINGS["enabled"]:
            self._send(409, {"ok": False, "error": "questions from the documents are off"})
            return
        drive = self._admin_question_drive(caller, self._read_json())
        if drive is None:
            return
        if not DOC_QUESTIONS_DUE.force(drive):
            self._send(409, {"ok": False, "error": "already running"})
            return
        _doc_questions_tick()
        self._admin_event("questions_regenerate", caller, drive)
        self._send(202, {"ok": True, "queued": True})

    # -- reindexing a drive (AG8, reindex.py) --------------------------------------
    def _admin_reindex_drives(self, caller):
        """The drives this administrator may reindex: those of the questions
        list plus the rooms on disk, within the administrator's reach."""
        roots = set(self._admin_question_drives(caller))
        if STORE.enabled:
            reach = self._admin_reach(caller)
            roots.update(r for r in STORE.rooms()
                         if corpus.drive_root_of_path(r) == r and reach(r))
        return sorted(roots)

    def _admin_reindex_list(self):
        caller = self._admin_caller()
        if caller is None:
            return
        roots = self._admin_reindex_drives(caller)
        counts = MIRROR.count_files_under(roots)
        drives = []
        for root in roots:
            drives.append({"drive": root, "name": root.rsplit("/", 1)[-1],
                           "kind": "store" if _store_holds(root) else "box",
                           "files": counts.get(corpus.norm(root), 0),
                           "run": REINDEX.get(root)})
        self._send(200, {"ok": True, "drives": drives,
                         "channel": WSFS.connected() if TWO_CHANNEL else None})

    def _admin_reindex_start(self):
        """Send one drive's files through the index again, in the background.
        The drive is decided here, never by the page: only one this administrator
        reaches, one run at a time."""
        caller = self._admin_caller()
        if caller is None or self._locked_guard():
            return
        if POWER.draining():
            self._send(409, {"ok": False, "error": "box_shutting_down"})
            return
        payload = self._read_json()
        drive = corpus.norm(str((payload if isinstance(payload, dict) else {}).get("drive")
                                or "").strip())
        if not drive or drive not in self._admin_reindex_drives(caller):
            self._send(404, {"ok": False, "error": "unknown drive"})
            return
        box_user = self._box_user()
        if not _store_holds(drive):
            if not box_user:
                self._send(409, {"ok": False, "error": "no_box_user"})
                return
            if not WSFS.connected():
                self._send(503, {"ok": False, "error": "no_channel"})
                return
        try:
            REINDEX.begin(drive, caller.user)
        except reindex.Busy:
            self._send(409, {"ok": False, "error": "already_running", "run": REINDEX.get(drive)})
            return
        try:
            HEAVY_SCHEDULER.submit(uuid.uuid4().hex, REINDEX_USER, drive,
                                   (drive, box_user, caller.user), worker=_reindex_worker)
        except scheduler.QueueFull:
            REINDEX.finish(drive, reindex.FAILED, "busy")
            state = REINDEX.get(drive) or {}
            self._admin_event("reindex_failed", caller, drive,
                              total=state.get("total"), processed=state.get("processed"),
                              indexed=state.get("indexed"), skipped=state.get("skipped"),
                              removed=state.get("removed"), failed=state.get("failed"),
                              error="busy", summary=state.get("metrics"))
            self._send(503, {"ok": False, "error": "busy"})
            return
        self._admin_event("reindex_start", caller, drive)
        self._send(202, {"ok": True, "run": REINDEX.get(drive)})

    def _admin_company_fact(self):
        def work(payload, user, base):
            fact = payload.get("fact")
            state = COMPANY.save_fact(fact, user, base)
            fact_id = fact.get("id") if isinstance(fact, dict) else None
            return fact_id or state["facts"][-1]["id"]
        self._company_change(work, "company_fact")

    def _admin_company_state(self):
        def work(payload, user, base):
            COMPANY.set_state(str(payload.get("id") or ""), payload.get("state"), user, base)
            return payload.get("id")
        self._company_change(work, "company_state")

    def _admin_company_delete(self):
        def work(payload, user, base):
            COMPANY.delete(str(payload.get("id") or ""), user, base)
            return payload.get("id")
        self._company_change(work, "company_delete")

    def _admin_company_restore(self):
        def work(payload, user, base):
            seq = payload.get("seq")
            if not isinstance(seq, int) or isinstance(seq, bool):
                raise company_profile.ProfileInvalid("seq must be a history entry number")
            COMPANY.restore(str(payload.get("id") or ""), seq, user, base)
            return payload.get("id")
        self._company_change(work, "company_restore")

    def _admin_company_settings(self):
        """{base, case_ref_required}: this app's choice whether a question or a
        task needs a case reference (AB8)."""
        def work(payload, user, base):
            COMPANY.set_case_ref_required(payload.get("case_ref_required"), user, base)
            return None, {"case_ref_required": payload.get("case_ref_required")}
        self._company_change(work, "company_settings")

    # -- case numbers (casenum.py) ------------------------------------------------
    @staticmethod
    def _case_peek(numbering):
        """(the next number, None) or (None, why not): nothing is taken."""
        register = _case_register()
        if numbering is None:
            return None, None
        if register is None:
            return None, "not_configured"
        try:
            return register.peek(numbering, _case_day()), None
        except casenum.CaseNumberError as e:
            return None, e.code
        except OSError as e:
            sys.stderr.write("[adapter] case numbers: %s\n" % e)
            return None, "unavailable"

    def _case_numbers_view(self):
        state = COMPANY.state()
        config = _purpose()
        choice = COMPANY.case_ref_choice()
        stored = COMPANY.case_numbering()
        numbering = _case_numbering()
        upcoming, problem = self._case_peek(numbering)
        return {"ok": True, "configured": COMPANY.configured, "shared": COMPANY.shared,
                "app": COMPANY.app_key, "revision": state["revision"],
                "mode": choice if isinstance(choice, str) else None,
                "case_ref_required": choice if isinstance(choice, bool) else None,
                "effective_mode": config["mode"],
                "asks_case_ref": config["mode"] != "off"
                and "case_ref" in purpose.offered(config),
                "numbering": stored, "numbering_valid": stored is None or numbering is not None,
                "pattern": config["pattern_text"] or None,
                "example": config.get("example") or None,
                "next": upcoming, "next_error": problem,
                "modes": list(purpose.MODES), "resets": list(casenum.RESETS),
                "tokens": casenum.TOKEN_HELP,
                "limits": {"max_template": casenum.MAX_TEMPLATE,
                           "max_prefix": casenum.MAX_PREFIX, "max_width": casenum.MAX_PAD,
                           "max_start": casenum.MAX_START,
                           "max_case_ref": casenum.MAX_CASE_REF}}

    def _admin_case_numbers(self, _query=""):
        """This app's case-number mode and numbering, with the next number."""
        if self._admin_caller() is None:
            return
        self._send(200, self._case_numbers_view())

    def _admin_case_numbers_save(self):
        """{base, mode?, numbering?}: this app's case-number mode (off | optional |
        required) and numbering ({template, prefix, start, reset}; null or an
        empty template: none). Kept in the company profile (its history) and
        in the admin events; numbers already issued stay as they are."""
        caller = self._admin_caller()
        if caller is None:
            return
        payload = self._read_json()
        if not isinstance(payload, dict):
            raise ValueError("expected a JSON object")
        base = payload.get("base")
        if not isinstance(base, int) or isinstance(base, bool):
            self._send(400, {"ok": False, "error": "invalid_profile",
                             "message": "base (the revision read) is required"})
            return
        mode = payload.get("mode")
        if mode is not None and mode not in purpose.MODES:
            self._send(400, casenum.SettingsInvalid(
                "mode", "mode_unknown", "mode must be off, optional or required").as_dict())
            return
        numbering, clear = None, False
        if "numbering" in payload:
            try:
                numbering = casenum.clean_settings(payload["numbering"])
            except casenum.SettingsInvalid as e:
                self._send(400, e.as_dict())
                return
            clear = numbering is None
        try:
            COMPANY.set_case_settings(_actor_label(caller), base, mode=mode,
                                      numbering=numbering.stored() if numbering else None,
                                      clear_numbering=clear)
        except company_profile.ProfileConflict:
            self._send(409, {"ok": False, "error": "profile_changed"})
            return
        except company_profile.ProfileInvalid as e:
            self._send(400, {"ok": False, "error": "invalid_profile", "message": str(e)[:300]})
            return
        except templates.TemplateInvalid as e:
            self._template_refusal(e)
            return
        except OSError as e:
            sys.stderr.write("[adapter] case numbers: not written: %s\n" % e)
            self._send(503, {"ok": False, "error": "templates_unwritable"})
            return
        self._admin_event("case_numbers_settings", caller, "company", app=COMPANY.app_key,
                          mode=mode, numbering=numbering.stored() if numbering else None,
                          cleared=clear)
        self._send(200, self._case_numbers_view())

    def _vat_rates_view(self):
        state = COMPANY.state()
        return {"ok": True, "configured": COMPANY.configured, "shared": COMPANY.shared,
                "revision": state["revision"], "table": vat.view(COMPANY.vat_rates()),
                "categories": list(vat.CATEGORIES),
                "suggestions": vat.suggestions(), "suggestions_as_of": vat.SUGGESTIONS_AS_OF,
                "limits": {"max_rates": vat.MAX_RATES, "max_note": vat.MAX_NOTE}}

    def _admin_vat_rates(self, _query=""):
        """The machine's VAT rate table (vat.py), shared by its apps, with a starting list
        of standard rates to check and take over."""
        if self._admin_caller() is None:
            return
        self._send(200, self._vat_rates_view())

    def _admin_vat_rates_save(self):
        """{base, table: {home, rates}}: replace the machine's VAT rate table (an empty
        `rates`: none, the documents alone). Checked whole (400 invalid_vat_rates with
        `field`), kept in the company profile (its history) and in the admin events."""
        caller = self._admin_caller()
        if caller is None:
            return
        payload = self._read_json()
        if not isinstance(payload, dict):
            raise ValueError("expected a JSON object")
        base = payload.get("base")
        if not isinstance(base, int) or isinstance(base, bool):
            self._send(400, {"ok": False, "error": "invalid_profile",
                             "message": "base (the revision read) is required"})
            return
        try:
            table = vat.clean(payload.get("table"))
            COMPANY.set_vat_rates(table, _actor_label(caller), base)
        except vat.RatesInvalid as e:
            self._send(400, e.as_dict())
            return
        except company_profile.ProfileConflict:
            self._send(409, {"ok": False, "error": "profile_changed"})
            return
        except company_profile.ProfileInvalid as e:
            self._send(400, {"ok": False, "error": "invalid_profile", "message": str(e)[:300]})
            return
        except templates.TemplateInvalid as e:
            self._template_refusal(e)
            return
        except OSError as e:
            sys.stderr.write("[adapter] VAT rates: not written: %s\n" % e)
            self._send(503, {"ok": False, "error": "templates_unwritable"})
            return
        self._admin_event("vat_rates_update", caller, "company", rates=len(table["rates"]),
                          home=table["home"])
        self._send(200, self._vat_rates_view())

    def _admin_case_numbers_preview(self):
        """{template, prefix?, start?, reset?} -> the number the next new case
        would get with these settings (the counter and the register as they
        are now), the first number of a period and the form; nothing is kept."""
        if self._admin_caller() is None:
            return
        payload = self._read_json()
        try:
            numbering = casenum.clean_settings(payload if isinstance(payload, dict) else None)
            if numbering is None:
                raise casenum.SettingsInvalid("template", "template_empty", "the template is empty")
        except casenum.SettingsInvalid as e:
            self._send(400, e.as_dict())
            return
        upcoming, problem = self._case_peek(numbering)
        first = numbering.render(numbering.start, _case_day())
        self._send(200, {"ok": True, "next": upcoming or first, "next_error": problem,
                         "first": first, "pattern": numbering.pattern_text(),
                         "canonical": casenum.canonical(numbering.parts)})

    def _case_identity(self):
        """(user, leader) of a case-number request, or None after the refusal."""
        if self._locked_guard():
            return None
        identity = self._read_vvs(need_drive=False)
        if identity is None:
            return None
        return identity[0] or "", self._is_leader()

    def _case_numbers_next(self):
        """The number a new case would get now (not taken: it is issued when the
        first question or task is sent), and the form a typed one must have."""
        if self._case_identity() is None:
            return
        self._read_json()
        config = _purpose()
        asks = config["mode"] != "off" and "case_ref" in purpose.offered(config)
        numbering = config.get("numbering") if asks else None
        upcoming, problem = self._case_peek(numbering)
        self._send(200, {"ok": True, "mode": config["mode"], "asks_case_ref": asks,
                         "case_numbering": numbering is not None, "next": upcoming,
                         "next_error": problem,
                         "pattern": config["pattern_text"] or None if asks else None,
                         "example": config.get("example") or None if asks else None})

    def _case_numbers_list(self):
        """{q?, offset?, limit?}: the case numbers of this app the caller may
        continue: their own (issued to them, or named in a request of theirs);
        a leader (as for the query log) everyone's. Without a user name: 403."""
        who = self._case_identity()
        if who is None:
            return
        user, leader = who
        payload = self._read_json()
        payload = payload if isinstance(payload, dict) else {}
        if not leader and not user.strip():
            self._send(403, {"ok": False, "error": "the case list needs a known user"})
            return
        register = _case_register()
        out = {"cases": [], "total": 0}
        if register is not None:
            out = register.entries(COMPANY.app_key, None if leader else user,
                                   str(payload.get("q") or "")[:casenum.MAX_CASE_REF],
                                   _review_int(payload, "offset", 0),
                                   _review_int(payload, "limit", 50) or 50)
        self._send(200, {"ok": True, "configured": register is not None,
                         "scope": "all" if leader else "own", **out})

    def _case_numbers_validate(self):
        """{case_ref}: does a typed number have the form (the template's, else the
        configured pattern)? A number issued earlier under another template
        passes when the caller may see it. `code` names the problem."""
        who = self._case_identity()
        if who is None:
            return
        user, leader = who
        payload = self._read_json()
        payload = payload if isinstance(payload, dict) else {}
        config = _purpose()
        register = _case_register()
        visible_to = None if leader else user
        app = COMPANY.app_key

        def known(ref):
            return register is not None and bool(visible_to is None or visible_to) \
                and register.known(ref, app, visible_to)
        value = " ".join(str(payload.get("case_ref") or "").split())
        code = casenum.check(value, config.get("numbering"), config.get("pattern"), known)
        self._send(200, {"ok": True, "valid": code is None, "code": code,
                         "message": casenum.MESSAGES.get(code), "case_ref": value,
                         "known": bool(value) and code is None and known(value),
                         "mode": config["mode"], "pattern": config["pattern_text"] or None,
                         "example": config.get("example") or None})

    def _company_param(self, query, key):
        """`key` of the query string, or of the JSON body of a POST."""
        if self.command == "POST":
            payload = self._read_json()
            value = payload.get(key) if isinstance(payload, dict) else None
            return value if isinstance(value, str) else None
        return (urllib.parse.parse_qs(query or "").get(key) or [None])[0]

    def _admin_company_history(self, query=""):
        if self._admin_caller() is None:
            return
        fact_id = self._company_param(query, "id")
        self._send(200, {"ok": True, "history": COMPANY.history(fact_id)})

    def _admin_company_documents(self, query=""):
        """Indexed files this administrator may read, to pick for a reading:
        this adapter's own index (an instance reads its own drives), within
        the administrator's reach and the ACL."""
        caller = self._admin_caller()
        if caller is None:
            return
        needle = company_profile.fold(self._company_param(query, "q") or "")
        visible = _visible(self._access())
        reach = self._admin_reach(caller)
        out = []
        for meta in MIRROR.files():
            path = meta.get("path") or ""
            if not path or (needle and needle not in company_profile.fold(path)) \
                    or not reach(path) or not visible(path):
                continue
            out.append({"path": path, "name": path.rsplit("/", 1)[-1],
                        "room": (corpus.drive_root_of_path(path) or "").rsplit("/", 1)[-1]})
        out.sort(key=lambda d: d["path"])
        self._send(200, {"ok": True, "documents": out[:MAX_PICKABLE_DOCUMENTS],
                         "truncated": len(out) > MAX_PICKABLE_DOCUMENTS})

    def _admin_company_extract(self):
        caller = self._admin_caller()
        if caller is None:
            return
        if not COMPANY.configured:
            self._send(409, {"ok": False, "error": "templates_not_configured"})
            return
        paths = self._read_json().get("paths")
        if not isinstance(paths, list) or not paths \
                or len(paths) > company_extract.MAX_DOCUMENTS \
                or any(not isinstance(p, str) or not p for p in paths):
            self._send(400, {"ok": False, "error": "invalid_documents",
                             "message": "1-%d document paths are expected"
                                        % company_extract.MAX_DOCUMENTS})
            return
        access = self._access()
        visible = _visible(access)
        reach = self._admin_reach(caller)
        paths = list(dict.fromkeys(corpus.norm(p) for p in paths))
        if any(not reach(p) or not MIRROR.get(p) or not visible(p) for p in paths):
            self._send(404, {"ok": False, "error": "not-found"})
            return
        if not COMPANY_READER.start(paths, caller.user, access, _actor_label(caller)):
            self._send(409, {"ok": False, "error": "busy"})
            return
        self._admin_event("company_extract", caller, "company", documents=len(paths))
        self._send(200, self._company_view())

    def _admin_company_extract_cancel(self):
        if self._admin_caller() is None:
            return
        COMPANY_READER.cancel()
        self._send(200, self._company_view())

    # -- voice I/O (on-box STT/TTS; voice.py) --------------------------------
    def _stt(self):
        """Recorded utterance -> text. The caller then sends that text through
        the normal /ui/ask path, so voice input changes nothing downstream:
        same retrieval, same grounding, same citations."""
        payload = self._read_json()
        if self._authenticate_optional_drive() is None:
            return
        raw_b64 = payload.get("audio_b64") or ""
        if not raw_b64:
            self._send(400, {"ok": False, "error": "Missing 'audio_b64'"})
            return
        try:
            audio = base64.b64decode(raw_b64)
        except Exception:  # noqa: BLE001
            self._send(400, {"ok": False, "error": "invalid audio_b64"})
            return
        try:
            text = voice.transcribe(audio,
                                    content_type=payload.get("content_type"),
                                    lang=payload.get("lang"))
        except voice.VoiceError as e:
            # 503, not 500: the pipeline is fine, this box just has no ears.
            self._send(503, {"ok": False, "error": str(e),
                             "available": voice.stt_available()})
            return
        self._send(200, {"ok": True, "text": text,
                         "lang": voice.normalize_lang(payload.get("lang"))})

    def _tts(self):
        """Answer text -> spoken audio. Returns the audio bytes directly so the
        UI can hand the blob straight to an <audio> element."""
        payload = self._read_json()
        if self._authenticate_optional_drive() is None:
            return
        text = str(payload.get("text") or "").strip()
        if not text:
            self._send(400, {"ok": False, "error": "Missing 'text'"})
            return
        try:
            audio, mime, truncated = voice.synthesize(text, lang=payload.get("lang"))
        except voice.VoiceError as e:
            self._send(503, {"ok": False, "error": str(e),
                             "available": voice.tts_available()})
            return
        # Header, not body: the body is audio, and the UI must still be able to
        # tell the user that only part of a long answer was read out.
        self._send_bytes(200, mime, audio,
                         {"X-Speech-Truncated": "1" if truncated else "0"})

    # -- storage unlock (LUKS2 luksOpen + mount; spec sec 2.2) ---------------
    def _unlock(self):
        payload = self._read_json()
        key = payload.get("storage_key") or payload.get("key") or ""
        try:
            STORAGE.unlock(key)
        except storage.StorageError as e:
            self._send(400, {"ok": False, "error": str(e)})
            return
        # A successful unlock clears any presence-lock and re-arms the watchdog.
        _PRESENCE_LOST[0] = False
        _LAST_STATUS_TS[0] = time.time()
        if WATCHDOG_ENFORCES:
            _WD_ARMED[0] = True
        self._send(200, {"ok": True, "locked": STORAGE.is_locked(),
                         "storage": STORAGE.status()})

    # -- user lifecycle events (E02) -----------------------------------------
    def _identity_lifecycle(self):
        """Receive a deletion / suspension / revocation (or reinstatement)
        from the ViVeSecBox. Only the mTLS channel or the box itself may send
        one: on plain HTTP anybody could lock a user out, or reinstate one."""
        if not self._trusted_channel():
            self._send(403, {"ok": False,
                             "error": "lifecycle events are accepted over mutual TLS only"})
            return
        payload = self._read_json()
        if not isinstance(payload, dict):
            self._send(400, {"ok": False, "error": "expected a JSON object"})
            return
        try:
            result = LIFECYCLE.apply(payload.get("event"), payload.get("user"),
                                     payload.get("upn"), payload.get("reason"),
                                     payload.get("event_id"))
        except lifecycle.LifecycleError as e:
            self._send(e.status, {"ok": False, "error": str(e)})
            return
        except lifecycle.LifecycleUnavailable as e:
            self._send(503, {"ok": False, "error": str(e)})
            return
        except OSError as e:
            # A lock is already enforced in memory; only the persistence failed.
            sys.stderr.write("[adapter] lifecycle state not persisted: %s\n" % e)
            self._send(500, {"ok": False, "error": "lifecycle state could not be persisted"})
            return
        keys = [k for k in (result["user"], result["upn"]) if k]
        cancelled = 0
        if result["state"] != "active":
            HEAVY_SCHEDULER.cancel_user(keys)
            TASKS.cancel_user(keys)
            PROPOSALS.drop_users(keys)
            cancelled = JOBS.cancel_user(keys)
            _pause_schedules(keys, task_schedule.USER_LOCKED)
        forget = getattr(DIRECTORY, "forget", None)
        if forget:
            for key in keys:
                forget(key)
        if result["state"] == lifecycle.EVENT_DELETED:
            # A deleted user's own profile (F1) is personal data of no further use.
            USER_PROFILES.forget(keys)
        sys.stderr.write("[adapter] lifecycle: user=%r event=%s -> %s (%d job(s) stopped)\n"
                         % (result["user"], payload.get("event"), result["state"], cancelled))
        self._send(200, dict(result, ok=True, cancelled_jobs=cancelled))

    def _admin_acl_effective(self):
        """Effective permission of a user (E03): principals, clearance and the
        decision, with its reason, for the given paths. `groups`/`roles` in
        the body replace the directory lookup (what-if check). The drive-level
        scope is decided per request by the ViVeSecBox and is not part of it.
        Trusted channel only: it reveals ACLs and folder names."""
        if not self._trusted_channel():
            self._send(403, {"ok": False,
                             "error": "available over mutual TLS or on the box only"})
            return
        payload = self._read_json()
        if not isinstance(payload, dict):
            raise ValueError("expected a JSON object")
        user = str(payload.get("user") or "").strip()
        if not user:
            raise ValueError("Missing 'user'")
        upn = str(payload.get("upn") or "").strip() or None
        if "groups" in payload or "roles" in payload:
            groups, roles = payload.get("groups") or [], payload.get("roles") or []
            if not isinstance(groups, list) or not isinstance(roles, list):
                raise ValueError("'groups' and 'roles' must be lists")
            info = directory.DirectoryInfo("override", [str(g) for g in groups],
                                           [str(r) for r in roles])
        else:
            info = DIRECTORY.lookup(identity.Identity(user, "admin", upn=upn))
        access = ACL.access_for(user, upn, info)
        out = {"ok": True, "user": user, "upn": upn,
               "principals": list(access.principals),
               "clearance": acl.level_name(access.clearance),
               "membership": {"known": access.membership_known, "source": info.source,
                              "error": info.error},
               "policy": ACL.settings(),
               "paths": [ACL.explain(p, access, MIRROR.acl_of) for p in _admin_paths(payload)]}
        under = str(payload.get("under") or "").strip()
        if under:
            visible = _visible(access)
            files = MIRROR.find(corpus.norm(under), "", files_only=True,
                                limit=INSIGHT_SCAN_LIMIT)
            shown = sum(1 for entry in files if visible(entry.get("path") or ""))
            out["under"] = {"path": corpus.norm(under), "files": len(files),
                            "visible": shown, "hidden": len(files) - shown}
        self._send(200, out)


def _admin_paths(payload):
    paths = payload.get("paths")
    if paths is None:
        paths = [payload["path"]] if payload.get("path") else []
    if not isinstance(paths, list) or len(paths) > 200:
        raise ValueError("'paths' must be a list of at most 200 paths")
    return [str(p) for p in paths if p]


def _ensure_tls_listener():
    # The mutual-TLS listener serves the ViVeSecBox only.
    if not integration.vivesecbox_surfaces(INTEGRATION):
        return None
    with _TLS_LOCK:
        if _TLS_SERVER[0] is not None:
            return _TLS_SERVER[0]
        tls_server = ThreadingHTTPServer((HOST, TLS_PORT), Handler)
        try:
            tls_server.socket = PROVISIONER.build_server_ssl_context().wrap_socket(
                tls_server.socket, server_side=True)
        except BaseException:
            tls_server.server_close()
            raise
        threading.Thread(target=tls_server.serve_forever, daemon=True).start()
        _TLS_SERVER[0] = tls_server
        print("  TLS         : mutual (client cert required), TLS 1.2+ on :%d" % TLS_PORT)
        return tls_server


def main():
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    vivesecbox = integration.vivesecbox_surfaces(INTEGRATION)
    print("ViVeSec AIBox adapter on http://%s:%d" % (HOST, PORT))
    print("  Integration :", INTEGRATION if vivesecbox else
          "%s (pairing, index sync, ws-fs, SSDP and mutual TLS off)" % INTEGRATION)
    print("  RAG backend :", RAG_URL, "(auth=%s)" % ("on" if RAG_API_KEY else "off"))
    print("  Tenant      :", TENANT_ID)
    print("  Drive prefix:", corpus.DRIVE_PREFIX)
    print("  Features    :", ", ".join(FEATURES))
    print("  Mirror      :", META_PATH or "(in-memory)")
    print("  Storage     :", "%s (watchdog=%s, %ds)" % (
        STORAGE.mode, "on" if WATCHDOG_ENFORCES else "off", WATCHDOG_SECONDS))
    print("  Sessions    :", "%s (idle=%ds, %d turns)" % (
        SESSIONS.spill_dir or "(in-memory)", SESSIONS.idle_seconds, SESSIONS.max_turns))
    print("  Read scope  :", "%s header | entitlements=%s | box probe=%s | all-drives=%s" % (
        scope.HEADER_OTHER_DRIVES,
        ENTITLEMENTS.path if ENTITLEMENTS else "off",
        "on (ttl %ds)" % DRIVE_PROBE.ttl if SCOPE_BOX_PROBE else "off",
        "ON (demo, no per-user filter)" if SCOPE_ALL_DRIVES else "off"))
    ident = IDENTITY.settings()
    print("  Identity    :", "mode=%s header=%s keys=%s | directory=%s | HTTP scope=%s" % (
        ident["mode"], ident["header"], ",".join(ident["keys"]) or "none",
        DIRECTORY.source, HTTP_SCOPE))
    if WEB_IDENTITY is not None:
        web = WEB_IDENTITY.settings()
        print("  Web channel :", "mode=%s app=%s audience=%s | local rooms=%s | links=%s" % (
            web["mode"], web["app"] or "-", "set" if web["audience"] else "unset",
            corpus.LOCAL_PREFIX or "off", "on" if LINK.enabled else "off"))
    print("  Lifecycle   :", LIFECYCLE.path or "(in-memory: events are lost on restart)")
    acl_settings = ACL.settings()
    print("  Access (ACL):", "mode=%s rules=%s default classification=%s clearance=%s" % (
        acl_settings["mode"], ACL.rules_path or "none",
        acl_settings["default_classification"], acl_settings["default_clearance"]))
    print("  Provisioning:", "%s | TLS=%s" % (
        "initialized" if PROVISIONER.is_initialized() else "not initialized",
        "on" if TLS_ENABLED and vivesecbox else "off"))
    print("  Generation  :", "%s via %s (mode=%s)" % (llm.GEN_MODEL, llm.OLLAMA_URL, llm.GENERATE))
    if vivesecbox:
        print("  WS-fs       :", "GET /api/v1/ws/fs (put-file retries=%d, delay=%.1fs)"
              % (PUTFILE_RETRIES, PUTFILE_RETRY_DELAY))
    else:
        print("  WS-fs       : off")
    print("  Files       :", FILES.root or "(disabled)")
    if STORE.enabled:
        print("  File store  :", "%s%s (upload scan=%s via %s, max %d MB, writers=%s)" % (
            STORE.root, " for %s" % STORE.prefix if vivesecbox else "", UPLOAD_SCAN, CLAMD.raw_address, STORE.max_bytes // (1024 * 1024),
            ",".join(sorted(STORE_WRITERS)) or "nobody"))
        if CLAMD.config_error and UPLOAD_SCAN != drivestore.SCAN_OFF:
            print("  File store  : ADAPTER_CLAMD refused (%s); uploads wait in quarantine"
                  % CLAMD.config_error)
        UPLOADS.start()
        VIDEOS.start()
        if DEFAULT_ROOMS:
            print("  Rooms       : default %s (created once)" % ", ".join(DEFAULT_ROOMS))
            threading.Thread(target=_ensure_default_rooms, name="default-rooms", daemon=True).start()
    else:
        print("  File store  :", "off (no ADAPTER_LOCAL_PREFIX)" if vivesecbox
              else "(disabled: ADAPTER_STORE_DIR empty)")
    print("  Company     :", "%s (shared, as %s)" % (COMPANY.root, COMPANY.app) if COMPANY.shared
          else (COMPANY._dir() or "off (no ADAPTER_TEMPLATES_DIR)"))
    _take_over_card()
    # SSDP/UPnP discovery so the ViVeSecBox finds us on the LAN (spec sec 2.5).
    responder = discovery.from_env(default_port=PORT, uuid_dir=PKI_DIR) if vivesecbox else None
    if responder is not None:
        print("  Discovery   :", "SSDP %s -> %s" % (responder.st, responder.current_location()))
        threading.Thread(target=responder.run, daemon=True).start()
    else:
        print("  Discovery   : off")
    # Physical factory-reset pin (spec sec 1: reset is a physical action).
    reset_mon = factory_reset.from_env(factory_reset_action)
    if reset_mon is not None:
        print("  Factory pin :", "armed (hold %.0fs)" % reset_mon.hold_seconds)
        threading.Thread(target=reset_mon.run, daemon=True).start()
    else:
        print("  Factory pin : off")
    if TLS_ENABLED and not vivesecbox:
        print("  TLS         : ADAPTER_TLS ignored in standalone mode (no ViVeSecBox peer)")
    elif TLS_ENABLED:
        if PROVISIONER.is_initialized():
            try:
                _ensure_tls_listener()
            except OSError as e:
                print("  TLS         : cannot bind :%d -> %s" % (TLS_PORT, e))
        else:
            print("  TLS         : requested but box not initialized -> HTTP only")
    if WATCHDOG_ENFORCES:
        threading.Thread(target=_watchdog_loop, daemon=True).start()
    threading.Thread(target=_maintenance_loop, daemon=True).start()
    threading.Thread(target=_schedule_loop, name="task-schedule", daemon=True).start()
    threading.Thread(target=_acl_loop, daemon=True).start()
    threading.Thread(target=_own_outputs_loop, name="own-outputs", daemon=True).start()
    if GRAPH.enabled and STORE.enabled and GRAPH_CATCHUP:
        threading.Thread(target=graph_catchup.loop, args=(_graph_catchup(),),
                         name="graph-catchup", daemon=True).start()
    if POWER.enabled:
        threading.Thread(target=_power_loop, name="box-power", daemon=True).start()
    print("  Power       :", "shutdown from the admin page via %s" % POWER.directory
          if POWER.enabled else "off (no ADAPTER_POWER_DIR)")
    if DOC_QUESTIONS_SETTINGS["enabled"]:
        threading.Thread(target=_doc_questions_loop, daemon=True).start()
    print("  Questions   :", "from documents on (quiet %ds, %s)" % (
        DOC_QUESTIONS_SETTINGS["quiet_seconds"], DOC_QUESTIONS.root or "in-memory")
        if DOC_QUESTIONS_SETTINGS["enabled"] else "from documents off")
    broker_port = int(os.environ.get("ADAPTER_GPU_BROKER_PORT", "0") or 0)
    if broker_port:
        gpu_gate.start_broker(gpu_gate.GATE, llm.OLLAMA_URL, broker_port)
    print("  GPU broker  :", "127.0.0.1:%d (background model calls wait for chat)"
          % broker_port if broker_port else "off")
    print("  Graph       :", GRAPH.url or "off")
    def _on_sigterm(signum, frame):
        raise KeyboardInterrupt

    try:
        signal.signal(signal.SIGTERM, _on_sigterm)
    except (ValueError, OSError):
        pass
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
        httpd.shutdown()
    finally:
        httpd.server_close()
        VIDEOS.stop()
        MIRROR.flush()


if __name__ == "__main__":
    main()

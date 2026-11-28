# -*- coding: utf-8 -*-
"""
KYC Portal Controller
Public-facing KYC application form — no login required.
Routes:
  GET/POST /contact/kyc              → multi-step form (also /kyc/apply)
  POST     /contact/kyc/send-otp    → send 6-digit OTP to email (JSON)
  POST     /contact/kyc/verify-otp  → verify OTP entered by user (JSON)
  GET      /kyc/success/<token>      → submission confirmation
  GET      /kyc/status/<token>       → check application status (public)
"""

import base64
import hashlib
import json
import logging
import random
import string
from datetime import datetime, timedelta

from odoo import http
from odoo.exceptions import UserError, ValidationError
from odoo.http import request
from odoo.tools.mimetypes import guess_mimetype

_logger = logging.getLogger(__name__)

# Fallback shown only when a genuinely unexpected exception occurs. Known
# business-rule rejections (age, passport dates, e-mail format, …) are raised
# as ValidationError/UserError and are surfaced verbatim instead, so the
# applicant always learns the real reason rather than a generic "try again".
GENERIC_SUBMIT_ERROR = 'Submission failed. Please try again or contact support.'
BINARY_READ_ERROR = (
    'Your signature or an uploaded document could not be read. '
    'Please re-draw your signature, re-upload the document and submit again.'
)

OTP_EXPIRY_MINUTES = 10

# ── OTP abuse throttling (persisted in ir.config_parameter so it holds
#    across worker processes; no new model/security wiring needed) ────
OTP_MAX_SEND_PER_EMAIL = 3      # sends per email per window
OTP_MAX_SEND_PER_IP = 12        # sends per IP per window (catches multi-email spam)
OTP_SEND_WINDOW_MINUTES = 15
OTP_MIN_RESEND_SECONDS = 60     # cooldown between two sends to the same email
OTP_MAX_ACTIVE_CODES = 3        # recent codes that stay valid until they expire
OTP_MAX_VERIFY_ATTEMPTS = 5     # wrong codes allowed before forcing a resend


class KYCPortalController(http.Controller):

    # ── Throttle helpers ────────────────────────────────────────────
    def _otp_throttle_key(self, bucket, identifier):
        digest = hashlib.sha256(identifier.encode('utf-8')).hexdigest()
        return f'kyc.otp.{bucket}.{digest}'

    def _otp_throttle_get(self, key):
        raw = request.env['ir.config_parameter'].sudo().get_param(key)
        if not raw:
            return {}
        try:
            return json.loads(raw)
        except (ValueError, TypeError):
            return {}

    def _otp_throttle_set(self, key, data):
        request.env['ir.config_parameter'].sudo().set_param(key, json.dumps(data))

    def _otp_throttle_allow(self, key, max_count, window_minutes, min_gap_seconds=None):
        """Sliding window counter. Returns True (and records the hit) if the
        caller is still under the limit, False if throttled."""
        now = datetime.utcnow()
        state = self._otp_throttle_get(key)
        window_start = state.get('window_start')
        count = state.get('count', 0)
        last_hit = state.get('last_hit')

        if window_start:
            try:
                started = datetime.fromisoformat(window_start)
                if now - started > timedelta(minutes=window_minutes):
                    window_start = None
                    count = 0
            except ValueError:
                window_start = None
                count = 0

        if min_gap_seconds and last_hit:
            try:
                if (now - datetime.fromisoformat(last_hit)).total_seconds() < min_gap_seconds:
                    return False
            except ValueError:
                pass

        if not window_start:
            window_start = now.isoformat()

        if count >= max_count:
            return False

        self._otp_throttle_set(key, {
            'window_start': window_start,
            'count': count + 1,
            'last_hit': now.isoformat(),
        })
        return True

    def _clear_otp_session(self):
        """Forget all OTP state for this browser session.

        Called when a code could not be delivered, so a code nobody can receive
        is never left sitting in the session — the form then forces a fresh send
        instead of accepting an entry against a message that never arrived.
        """
        for key in ('kyc_otp', 'kyc_otp_codes', 'kyc_otp_email', 'kyc_otp_expiry',
                    'kyc_email_verified', 'kyc_verified_email', 'kyc_verified_at'):
            request.session.pop(key, None)

    def _otp_resend_wait(self, email):
        """Seconds still to wait before another code may go to this address.

        Mirrors the server-side cooldown so the UI can count down honestly
        instead of offering a Resend button the server will only reject.
        """
        state = self._otp_throttle_get(self._otp_throttle_key('send', email))
        last = state.get('last_hit')
        if not last:
            return 0
        try:
            elapsed = (datetime.utcnow() - datetime.fromisoformat(last)).total_seconds()
        except (ValueError, TypeError):
            return 0
        return max(0, int(OTP_MIN_RESEND_SECONDS - elapsed))

    #: Outbound addresses on these domains are never permitted: the relay does
    #: not own them, and the tenant does not authorise PARK sending as them.
    _forbidden_sender_domains = ('parkgroup.ae',)

    def _otp_sender_address(self):
        """The From address for applicant mail.

        It MUST be an address the SMTP relay is authorised to send as, and it
        must never be on a domain we are not permitted to send from: several
        companies carry a contact address (e.g. accounts@parkgroup.ae) that the
        relay refuses with 553 anyway, so it is excluded outright rather than
        used as a last-resort fallback.
        """
        icp = request.env['ir.config_parameter'].sudo()
        candidates = [
            icp.get_param('kyc.email_sender'),
            icp.get_param('mail.default.from'),
        ]
        for value in candidates:
            if not value:
                continue
            # 'PARK Group <parkgroup@sgctech.ai>' -> 'parkgroup@sgctech.ai'
            address = value.split('<')[-1].strip().strip('>').strip() if '<' in value else value.strip()
            if '@' not in address:
                continue
            domain = address.rsplit('@', 1)[-1].strip().lower()
            if domain in self._forbidden_sender_domains:
                _logger.warning(
                    'Refusing KYC OTP sender %s: domain %s is not authorised for outbound mail.',
                    address, domain)
                continue
            if address != value:
                _logger.info("KYC OTP sender resolved to %s (from %r)", address, value)
            return address
        return 'noreply@example.com'

    # ─────────────────────────────────────────────────────────────
    # POST /contact/kyc/send-otp  — generate & email OTP (JSON)
    # ─────────────────────────────────────────────────────────────
    @http.route('/contact/kyc/send-otp', type='jsonrpc', auth='public', website=True, methods=['POST'])
    def kyc_send_otp(self, email=None, **kw):
        if not email or '@' not in email:
            return {'success': False, 'error': 'Please enter a valid email address.'}

        email = email.strip().lower()

        email_key = self._otp_throttle_key('send', email)
        ip_key = self._otp_throttle_key('send-ip', request.httprequest.remote_addr or 'unknown')

        if not self._otp_throttle_allow(
            email_key, OTP_MAX_SEND_PER_EMAIL, OTP_SEND_WINDOW_MINUTES,
            min_gap_seconds=OTP_MIN_RESEND_SECONDS,
        ):
            wait = self._otp_resend_wait(email)
            _logger.info("KYC OTP resend blocked for %s, %ss remaining", email, wait)
            return {
                'success': False,
                'error': (f'Please wait {wait} more second{"s" if wait != 1 else ""} '
                          'before requesting another code.') if wait else
                         'Please wait a moment before requesting another code.',
                'retry_after': wait,
            }

        if not self._otp_throttle_allow(ip_key, OTP_MAX_SEND_PER_IP, OTP_SEND_WINDOW_MINUTES):
            _logger.warning("KYC OTP send throttled for IP %s", request.httprequest.remote_addr)
            return {'success': False, 'error': 'Too many requests. Please try again later.'}

        # Generate 6-digit OTP
        otp = ''.join(random.choices(string.digits, k=6))
        expiry = (datetime.utcnow() + timedelta(minutes=OTP_EXPIRY_MINUTES)).isoformat()

        # Store in session. Keep the few most recent codes valid rather than
        # invalidating the previous one on every send: the emails are titled
        # identically, so anyone who opened an older one had no way to tell it
        # was stale and just saw a bare "Incorrect code". Every code came from
        # the same mailbox, still expires in OTP_EXPIRY_MINUTES, and sends are
        # rate limited, so accepting the recent ones proves the same thing.
        active = [{'c': otp, 'e': expiry}]
        for entry in (request.session.get('kyc_otp_codes') or []):
            if not (isinstance(entry, dict) and entry.get('c') and entry.get('e')):
                continue
            active.append({'c': entry['c'], 'e': entry['e']})
            if len(active) >= OTP_MAX_ACTIVE_CODES:
                break

        request.session['kyc_otp_codes'] = active
        request.session['kyc_otp_email'] = email
        request.session['kyc_otp_expiry'] = expiry   # newest, for reference
        request.session['kyc_email_verified'] = False

        # A fresh code resets any prior failed-attempt count for this email
        self._otp_throttle_set(self._otp_throttle_key('verify-attempts', email), {'count': 0})

        # Send email via Odoo mail
        try:
            company = request.env.company
            email_sender = self._otp_sender_address()
            # The footer must not surface a contact address on a domain we are
            # not authorised to correspond from.
            footer_email = company.email
            if footer_email and footer_email.rsplit('@', 1)[-1].strip().lower() \
                    in self._forbidden_sender_domains:
                footer_email = False
            company_footer = ' &nbsp;|&nbsp; '.join(
                filter(None, [company.name, company.phone, footer_email]))
            mail_vals = {
                'subject': 'Your KYC Email Verification Code',
                'email_to': email,
                'email_from': email_sender,
                'body_html': f"""
                <div style="font-family:Arial,sans-serif;max-width:520px;margin:0 auto;padding:20px;">
                  <div style="background:#10243B;padding:20px 24px;border-radius:10px 10px 0 0;text-align:center;">
                    <h2 style="color:#fff;margin:0;font-size:1.3rem;">&#128272; Email Verification</h2>
                  </div>
                  <div style="background:#fff;border:1px solid #e5e7eb;border-top:none;padding:28px 24px;border-radius:0 0 10px 10px;">
                    <p style="color:#374151;font-size:.95rem;">You are submitting a KYC application. Use the code below to verify your email address:</p>
                    <div style="background:#f9fafb;border:2px dashed #C8A24A;border-radius:10px;padding:20px;text-align:center;margin:20px 0;">
                      <div style="font-size:2.5rem;font-weight:800;letter-spacing:12px;color:#10243B;">{otp}</div>
                      <p style="color:#6b7280;font-size:.8rem;margin:8px 0 0;">Valid for {OTP_EXPIRY_MINUTES} minutes</p>
                    </div>
                    <p style="color:#6b7280;font-size:.82rem;">If you did not request this, please ignore this email.</p>
                    <hr style="border:none;border-top:1px solid #e5e7eb;margin:16px 0;"/>
                    <p style="color:#9ca3af;font-size:.75rem;text-align:center;">
                             {company_footer}
                    </p>
                  </div>
                </div>""",
                'auto_delete': True,
            }
            mail = request.env['mail.mail'].sudo().create(mail_vals)
            mail.send()

            # mail.send() does NOT raise when the relay refuses the message: it
            # records the outcome on the record and returns False. Combined with
            # auto_delete=True above, a successful send deletes the record while a
            # refused one survives in state 'exception' (SMTP error in
            # failure_reason). Reporting success without checking this is exactly
            # what let the form claim "code sent" while nothing was delivered.
            if mail.exists() and mail.state != 'sent':
                reason = (mail.failure_reason or 'SMTP did not accept the message').strip()
                _logger.error(
                    "KYC OTP delivery FAILED for %s (mail id=%s, state=%s): %s",
                    email, mail.id, mail.state, reason.splitlines()[0] if reason else '',
                )
                self._clear_otp_session()
                return {
                    'success': False,
                    'error': 'We could not deliver a code to that address. '
                             'Please check the address and try again.',
                }

            _logger.info("KYC OTP sent to %s (mail id=%s)", email, mail.id)
        except Exception as e:
            _logger.error("KYC OTP mail failed for %s: %s", email, e)
            self._clear_otp_session()
            return {'success': False, 'error': 'Could not send email. Please try again.'}

        return {
            'success': True,
            'message': f'Verification code sent to {email}',
            'cooldown': OTP_MIN_RESEND_SECONDS,
        }

    # ─────────────────────────────────────────────────────────────
    # POST /contact/kyc/verify-otp — validate OTP entered (JSON)
    # ─────────────────────────────────────────────────────────────
    @http.route('/contact/kyc/verify-otp', type='jsonrpc', auth='public', website=True, methods=['POST'])
    def kyc_verify_otp(self, email=None, otp=None, **kw):
        if not email or not otp:
            return {'success': False, 'error': 'Missing email or code.'}

        email = email.strip().lower()
        otp = otp.strip()

        attempts_key = self._otp_throttle_key('verify-attempts', email)
        attempts_state = self._otp_throttle_get(attempts_key)
        attempts = attempts_state.get('count', 0)

        if attempts >= OTP_MAX_VERIFY_ATTEMPTS:
            return {'success': False, 'error': 'Too many incorrect attempts. Please request a new code.'}

        stored_email = request.session.get('kyc_otp_email', '')

        if stored_email != email:
            return {'success': False, 'error': 'Email does not match. Please re-send the code.'}

        # Codes are held newest-first; also tolerate the older single-code shape.
        entries = [e for e in (request.session.get('kyc_otp_codes') or [])
                   if isinstance(e, dict) and e.get('c')]
        if not entries and request.session.get('kyc_otp'):
            entries = [{'c': request.session['kyc_otp'],
                        'e': request.session.get('kyc_otp_expiry')}]

        now_iso = datetime.utcnow().isoformat()
        matched = False
        saw_expired = False
        for entry in entries:
            if entry['c'] != otp:
                continue
            if entry.get('e') and now_iso <= entry['e']:
                matched = True
            else:
                saw_expired = True
            break

        if not matched:
            self._otp_throttle_set(attempts_key, {'count': attempts + 1})
            _logger.info("KYC OTP verify failed for %s (attempt %s of %s, matched_but_expired=%s)",
                         email, attempts + 1, OTP_MAX_VERIFY_ATTEMPTS, saw_expired)
            if saw_expired:
                return {'success': False, 'error': 'That code has expired. Please request a new one.'}
            if attempts + 1 >= OTP_MAX_VERIFY_ATTEMPTS:
                return {'success': False, 'error': 'Too many incorrect attempts. Please request a new code.'}
            return {'success': False, 'error': 'Incorrect code. Please check your email and try again.'}

        # Mark verified in session; reset the attempt counter
        self._otp_throttle_set(attempts_key, {'count': 0})
        request.session['kyc_email_verified'] = True
        request.session['kyc_verified_email'] = email
        # Session values are JSON round-tripped by Odoo: http.Session.__setitem__
        # runs json.loads(json.dumps(value)), so storing a datetime object raises
        # TypeError and the whole verify call fails with a server error. Store a
        # plain string in Odoo's Datetime format so it can be used directly.
        request.session['kyc_verified_at'] = datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')
        # The codes have served their purpose; drop them so a used code cannot
        # be replayed within the same session.
        request.session.pop('kyc_otp_codes', None)
        request.session.pop('kyc_otp', None)
        _logger.info("KYC email verified: %s", email)
        return {'success': True, 'message': 'Email verified successfully!'}

    # ─────────────────────────────────────────────────────────────
    # GET /contact/kyc — render the application form
    # ─────────────────────────────────────────────────────────────
    @http.route(['/contact/kyc', '/kyc/apply'], type='http', auth='public', website=True, methods=['GET'], sitemap=False)
    def kyc_form(self, **kw):
        env = request.env
        countries = env['res.country'].sudo().search([], order='name')
        source_funds = env['kyc.source.funds'].sudo().search([])
        source_wealth = env['kyc.source.wealth'].sudo().search([])
        currencies = env['res.currency'].sudo().search([('active', '=', True)], order='name')
        return request.render('kyc_management.portal_kyc_form', {
            'company': env.company,
            'countries': countries,
            'source_funds': source_funds,
            'source_wealth': source_wealth,
            'currencies': currencies,
            'error': {},
            'values': {},
        })

    # ─────────────────────────────────────────────────────────────
    # POST /kyc/apply — process form submission
    # ─────────────────────────────────────────────────────────────
    @http.route(['/contact/kyc', '/kyc/apply'], type='http', auth='public', website=True, methods=['POST'], csrf=True)
    def kyc_form_submit(self, **post):
        env = request.env
        error = {}
        values = dict(post)

        # ── Email verification check ───────────────────────────
        if not request.session.get('kyc_email_verified'):
            error['email'] = 'Email address must be verified before submitting.'
        elif request.session.get('kyc_verified_email', '').lower() != post.get('email', '').strip().lower():
            error['email'] = 'Verified email does not match. Please re-verify.'

        # ── Required field validation (AML KYC mandatory fields) ──────────────────────────
        # Core identity (always required)
        core_required = [
            'first_name', 'last_name', 'email', 'phone',
            'date_of_birth', 'gender', 'nationality_id',
            'residential_address', 'residential_city', 'residential_country_id',
        ]
        for field in core_required:
            if not post.get(field):
                error[field] = 'This field is required.'

        # Identity document: Passport (number + country + expiry) OR Emirates ID
        has_passport_number = bool(post.get('passport_number', '').strip())
        has_passport_country = bool(post.get('passport_country_id'))
        has_passport_expiry = bool(post.get('passport_expiry_date'))
        has_emirates_id = bool(post.get('emirates_id', '').strip())

        if not has_emirates_id:
            # If no Emirates ID, passport details are mandatory
            if not has_passport_number:
                error['passport_number'] = 'Passport Number is required (or provide Emirates ID).'
            if not has_passport_country:
                error['passport_country_id'] = 'Passport Issuing Country is required (or provide Emirates ID).'
            if not has_passport_expiry:
                error['passport_expiry_date'] = 'Passport Expiry Date is required (or provide Emirates ID).'

        # Employment & Financial (AML mandatory)
        employment_financial_required = [
            'employment_status', 'purpose_of_transaction', 'payment_method',
            'annual_income', 'politically_exposed_person',
        ]
        for field in employment_financial_required:
            if not post.get(field):
                error[field] = 'This field is required.'

        # ── Source of funds: one primary source required ──────
        if not post.get('source_of_funds_id'):
            error['source_of_funds_id'] = 'Please select your source of funds.'

        # ── Identity document: passport OR emirates ID required ─
        passport_file = request.httprequest.files.get('passport_document')
        emirates_file = request.httprequest.files.get('emirates_id_document')
        has_passport = passport_file and passport_file.filename
        has_emirates = emirates_file and emirates_file.filename
        if not has_passport and not has_emirates:
            error['id_document'] = 'Please upload at least one identity document (Passport or Emirates ID).'

        # ── Consent validation ─────────────────────────────────
        for consent in ['consent_terms_conditions', 'consent_privacy_policy',
                        'consent_data_processing', 'consent_aml_kyc']:
            if not post.get(consent):
                error[consent] = 'You must accept this to proceed.'

        # ── Signature validation ───────────────────────────────
        if not post.get('signature_data'):
            error['signature_data'] = 'Please draw your signature.'

        # ── Business rules mirrored from kyc.application constraints ──
        # These MUST run before create(). The model raises ValidationError from
        # @api.constrains *after* the INSERT, and because this controller
        # catches the exception to render a friendly page, the transaction is
        # not aborted — Odoo then commits the row. That produced the worst
        # possible outcome: the applicant saw "Submission failed" while an
        # application that violates the rule was silently persisted.
        dob_raw = (post.get('date_of_birth') or '').strip()
        if dob_raw:
            try:
                dob = datetime.strptime(dob_raw, '%Y-%m-%d').date()
                today = datetime.now().date()
                age = today.year - dob.year
                if (today.month, today.day) < (dob.month, dob.day):
                    age -= 1
                if age < 18:
                    # Flag the field AND the top banner: applicants read the
                    # banner first, so it must never hide the real reason.
                    error['date_of_birth'] = 'Applicant must be at least 18 years old.'
                    error['_global'] = error['date_of_birth']
            except ValueError:
                error['date_of_birth'] = 'Please enter a valid date of birth.'
                error['_global'] = error['date_of_birth']

        # ISO YYYY-MM-DD strings compare lexicographically the same as dates.
        pi_raw = (post.get('passport_issue_date') or '').strip()
        pe_raw = (post.get('passport_expiry_date') or '').strip()
        if pi_raw and pe_raw and pi_raw >= pe_raw:
            error['passport_expiry_date'] = 'Passport expiry date must be after the issue date.'
            error['_global'] = error['passport_expiry_date']

        if error:
            countries = env['res.country'].sudo().search([], order='name')
            source_funds = env['kyc.source.funds'].sudo().search([])
            source_wealth = env['kyc.source.wealth'].sudo().search([])
            currencies = env['res.currency'].sudo().search([('active', '=', True)], order='name')
            return request.render('kyc_management.portal_kyc_form', {
                'company': env.company,
                'countries': countries,
                'source_funds': source_funds,
                'source_wealth': source_wealth,
                'currencies': currencies,
                'error': error,
                'values': values,
            })

        # ── Build record vals ──────────────────────────────────
        def _int_or_false(v):
            try:
                return int(v) if v else False
            except (ValueError, TypeError):
                return False

        def _date_or_false(v):
            if not v:
                return False
            try:
                datetime.strptime(v, '%Y-%m-%d')
                return v
            except ValueError:
                return False

        def _file(field_name):
            f = request.httprequest.files.get(field_name)
            if f and f.filename:
                try:
                    f.seek(0)
                except Exception:
                    pass
                return base64.b64encode(f.read())
            return False

        def _file_is_image(field_name):
            """True when the uploaded document's *content* is an image.

            The backend form picks its preview widget from this flag. Odoo's
            image widget falls back to a placeholder for anything that is not
            an image, so PDF passports/IDs used to render as an empty box —
            the applicant's document was stored correctly but invisible to
            staff. Content sniffing (not the filename) decides, because the
            file may be a scan mislabelled .jpg or a photo mislabelled .pdf.
            """
            f = request.httprequest.files.get(field_name)
            if not (f and f.filename):
                return False
            mime = ''
            try:
                f.seek(0)
                raw = f.read() or b''
                try:
                    f.seek(0)
                except Exception:
                    pass
                mime = guess_mimetype(raw) if raw else ''
            except Exception:
                mime = ''
            if not mime:
                mime = (f.mimetype or '')
            return bool(mime) and mime.split('/', 1)[0].lower() == 'image'

        def _sig_b64(data_url):
            """Strip data:image/png;base64, prefix from canvas export."""
            if data_url and ',' in data_url:
                return data_url.split(',', 1)[1].encode()
            return data_url.encode() if data_url else False

        # Single primary source of funds / wealth (the portal sends one id each)
        source_of_funds_id = _int_or_false(post.get('source_of_funds_id'))
        source_of_wealth_id = _int_or_false(post.get('source_of_wealth_id'))

        # ── Find or create res.partner for this applicant ─────
        email_clean = post.get('email', '').strip().lower()
        first = post.get('first_name', '').strip()
        last  = post.get('last_name', '').strip()
        full_name = f"{first} {last}".strip() or email_clean
        partner = env['res.partner'].sudo().search(
            [('email', '=', email_clean)], limit=1)
        if not partner:
            # Avoid custom unique-name / unique-phone constraints
            existing_name = env['res.partner'].sudo().search(
                [('name', '=ilike', full_name)], limit=1)
            partner_name = full_name if not existing_name else f"{full_name} ({email_clean})"
            partner = env['res.partner'].sudo().create({
                'name': partner_name,
                'email': email_clean,
                'is_company': False,
            })

        vals = {
            'partner_id': partner.id,
            'first_name': first,
            'last_name': last,
            'email': email_clean,
            'phone': post.get('phone', '').strip(),
            'date_of_birth': _date_or_false(post.get('date_of_birth')),
            'gender': post.get('gender'),
            'nationality_id': _int_or_false(post.get('nationality_id')),
            'passport_number': post.get('passport_number', '').strip(),
            'passport_country_id': _int_or_false(post.get('passport_country_id')),
            'passport_issue_date': _date_or_false(post.get('passport_issue_date')),
            'passport_expiry_date': _date_or_false(post.get('passport_expiry_date')),
            'residency_visa_no': post.get('residency_visa_no', '').strip(),
            'residency_expiry_date': _date_or_false(post.get('residency_expiry_date')),
            'place_of_birth': post.get('place_of_birth', '').strip(),
            'aliases': post.get('aliases', '').strip(),
            'emirates_id': post.get('emirates_id', '').strip(),
            'residential_address': post.get('residential_address', '').strip(),
            'residential_city': post.get('residential_city', '').strip(),
            'residential_state': post.get('residential_state', '').strip(),
            'residential_country_id': _int_or_false(post.get('residential_country_id')),
            'residential_postal_code': post.get('residential_postal_code', '').strip(),
            'employment_status': post.get('employment_status'),
            'occupation': post.get('occupation', '').strip(),
            'employer_name': post.get('employer_name', '').strip(),
            'employer_address': post.get('employer_address', '').strip(),
            'years_in_role': _int_or_false(post.get('years_in_role')),
            'source_of_funds_id': source_of_funds_id or False,
            'source_of_wealth_id': source_of_wealth_id or False,
            'purpose_of_transaction': post.get('purpose_of_transaction'),
            'payment_method': post.get('payment_method'),
            'annual_income': float(post.get('annual_income') or 0) or False,
            'currency_id': _int_or_false(post.get('currency_id')),
            'politically_exposed_person': post.get('politically_exposed_person'),
            'pep_details': post.get('pep_details', '').strip(),
            'consent_terms_conditions': bool(post.get('consent_terms_conditions')),
            'consent_privacy_policy': bool(post.get('consent_privacy_policy')),
            'consent_data_processing': bool(post.get('consent_data_processing')),
            'consent_aml_kyc': bool(post.get('consent_aml_kyc')),
            # The gate above guarantees this address was proven reachable via the
            # emailed one-time code, so record that fact: it is the address staff
            # can rely on for later communication.
            'email_verified': True,
            'email_verified_date': request.session.get('kyc_verified_at') or fields_datetime_now(),
            'signature_image': _sig_b64(post.get('signature_data')),
            'signature_timestamp': fields_datetime_now(),
            'signature_location': request.httprequest.environ.get('HTTP_X_FORWARDED_FOR', ''),
            'state': 'submitted',
            'submitted_date': fields_datetime_now(),
            # File uploads — field names match template input name="" attributes
            'passport_document': _file('passport_document'),
            'passport_document_is_image': _file_is_image('passport_document'),
            'emirates_id_document': _file('emirates_id_document'),
            'emirates_id_document_is_image': _file_is_image('emirates_id_document'),
            'proof_of_address_document': _file('proof_of_address_document'),
            'proof_of_address_document_is_image': _file_is_image('proof_of_address_document'),
        }

        # Remove False file fields so existing records aren't cleared
        vals = {k: v for k, v in vals.items() if v is not False or k in (
            'source_of_funds_id', 'source_of_wealth_id',
        )}

        # ── Reject malformed binary payloads BEFORE create() ────────
        # Odoo base64-decodes every Binary field during create(); a bad value
        # (e.g. a truncated canvas data-URL) raises an opaque ValueError that
        # used to surface as the generic banner above. Fail fast instead, with
        # a message that tells the applicant what to redo.
        for _bin_field in ('signature_image', 'passport_document',
                           'emirates_id_document', 'proof_of_address_document'):
            _bin_val = vals.get(_bin_field)
            if not _bin_val:
                continue
            try:
                base64.b64decode(_bin_val)
            except Exception:
                _logger.error(
                    "KYC invalid base64 in %s (len=%d prefix=%r)",
                    _bin_field, len(_bin_val), _bin_val[:40])
                raise ValidationError(BINARY_READ_ERROR)

        try:
            # Belt-and-braces: even a rule we failed to pre-check must not
            # leave a committed row. The savepoint undoes the INSERT when a
            # @api.constrains raises, so a rejection writes nothing at all.
            with env.cr.savepoint():
                application = env['kyc.application'].sudo().create(vals)
                # Generate approval token (normally done by action_submit; portal creates directly)
                if not application.approval_token:
                    application._generate_approval_token()
            _logger.info("KYC portal submission: %s (id=%d) token=%s",
                         application.kyc_id, application.id, application.approval_token)

            # ── Auto-create CRM lead from KYC submission ─────────
            try:
                source = env.ref('kyc_management.crm_source_kyc_portal', raise_if_not_found=False)
                campaign = env.ref('kyc_management.campaign_kyc_portal', raise_if_not_found=False)
                crm_lead = env['crm.lead'].sudo().create({
                    'name': f'KYC: {full_name}',
                    'email_from': email_clean,
                    'phone': post.get('phone', '').strip(),
                    'partner_name': full_name,
                    'type': 'lead',
                    'source_id': source.id if source else False,
                    'description': f'KYC Application #{application.kyc_id}\nStatus: Submitted\nOccupation: {post.get("occupation", "N/A")}\nAnnual Income: {post.get("annual_income", "N/A")}',
                    'campaign_id': campaign.id if campaign else False,
                })
                application.lead_id = crm_lead.id
                _logger.info("CRM lead created: %d for KYC %s", crm_lead.id, application.kyc_id)
            except Exception as e:
                _logger.warning("CRM lead creation failed for KYC %s: %s", application.kyc_id, e)
            
            # Clear OTP session data
            for k in ('kyc_otp', 'kyc_otp_codes', 'kyc_otp_email', 'kyc_otp_expiry',
                      'kyc_email_verified', 'kyc_verified_email', 'kyc_verified_at'):
                request.session.pop(k, None)
        except Exception as e:
            # Log the full traceback for operators…
            _logger.exception("KYC portal create failed")
            # …drop any ORM cache entries left dangling by a savepoint rollback…
            try:
                env.invalidate_all()
            except Exception:
                pass
            raw = str(e).strip() or e.__class__.__name__
            # …but tell the applicant the real reason, not a generic banner.
            if isinstance(e, (ValidationError, UserError)):
                error['_global'] = raw
                # Attribute rule rejections to the field that caused them so
                # the message renders next to the input, not just at the top.
                lowered = raw.lower()
                if 'date_of_birth' in lowered or '18 years' in lowered:
                    error['date_of_birth'] = raw
                elif 'passport' in lowered:
                    error['passport_issue_date'] = raw
                elif '@' in raw and 'email' in lowered:
                    error['email'] = raw
            elif 'base64' in raw:
                error['_global'] = BINARY_READ_ERROR
                error['signature_data'] = 'Signature could not be read — please re-draw and submit again.'
            else:
                error['_global'] = GENERIC_SUBMIT_ERROR
            countries = env['res.country'].sudo().search([], order='name')
            source_funds = env['kyc.source.funds'].sudo().search([])
            source_wealth = env['kyc.source.wealth'].sudo().search([])
            currencies = env['res.currency'].sudo().search([('active', '=', True)], order='name')
            return request.render('kyc_management.portal_kyc_form', {
                'company': env.company,
                'countries': countries,
                'source_funds': source_funds,
                'source_wealth': source_wealth,
                'currencies': currencies,
                'error': error,
                'values': values,
            })

        return request.redirect(f'/kyc/success/{application.approval_token}')

    # ─────────────────────────────────────────────────────────────
    # GET /kyc/success/<token> — submission confirmation
    # ─────────────────────────────────────────────────────────────
    @http.route('/kyc/success/<string:token>', type='http', auth='public', website=True)
    def kyc_success(self, token, **kw):
        application = request.env['kyc.application'].sudo().search(
            [('approval_token', '=', token)], limit=1
        )
        if not application:
            return request.not_found()
        return request.render('kyc_management.portal_kyc_success', {
            'application': application,
            'company': application.company_id,
        })

    # ─────────────────────────────────────────────────────────────
    # GET /kyc/status/<token> — public status check
    # ─────────────────────────────────────────────────────────────
    @http.route('/kyc/status/<string:token>', type='http', auth='public', website=True)
    def kyc_status(self, token, **kw):
        application = request.env['kyc.application'].sudo().search(
            [('approval_token', '=', token)], limit=1
        )
        if not application:
            return request.not_found()
        return request.render('kyc_management.portal_kyc_status', {
            'application': application,
            'company': application.company_id,
        })


def fields_datetime_now():
    from odoo import fields
    return fields.Datetime.now()

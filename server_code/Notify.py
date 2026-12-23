# Notify — Server Module. Emails about reservations, sent with Anvil's Email service.
#   guests: reminder (Auto.py, hours before) / confirmed / request received / declined / cancelled / changed, in the booking's language,
#           with the restaurant's own message (Settings → Emails) and the private link to their reservation
#   staff:  "approval needed" the moment a booking goes pending (to the restaurant's alert address, or the owner)
#   team:   an invitation when someone is given access
# Every caller wraps these in try/except: a failed email must never break a booking.
import hashlib
import re
from datetime import datetime, time, timedelta, timezone
from urllib.parse import quote

import anvil.server

from . import Booking as B

TEXT = {
    "en": {
        "days": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
        "months": ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"],
        "date_fmt": "{wd} {d} {m}",
        "s_confirmed": "Your table at {r} is confirmed", "s_pending": "We've received your request – {r}",
        "s_declined": "About your reservation request at {r}", "s_cancelled": "Your reservation at {r} is cancelled",
        "s_changed": "Your reservation at {r} has been updated",
        "b_confirmed": "We look forward to welcoming you.",
        "b_pending": "Thank you for your request. The restaurant will confirm it shortly, and we'll email you as soon as they do.",
        "b_declined": "Unfortunately the restaurant can't accept your request for this time. Please choose another time, or call them.",
        "b_cancelled": "Your reservation has been cancelled. We hope to see you another time.",
        "b_changed": "Your reservation has been updated. Here are the details.",
        "s_reminder": "See you soon at {r}", "b_reminder": "A short reminder of your table. Please tell the restaurant whether you're coming: it takes one tap.",
        "coming": "Yes, we're coming (or cancel)", "cal": "The attached file adds this to your calendar.", "table_at": "Table at {r}",
        "hello": "Dear {n},", "date": "Date", "time": "Time", "guests": "Guests",
        "manage": "View, change or cancel your reservation", "private": "This link is private: anyone who has it can change your reservation.",
        "book_again": "Book another time",
        "special": "Please note: on this day the restaurant serves a special menu, {t}. You confirmed you understand this when you booked.",
        "notice": "If your plans change, please cancel at least {h} hours before your visit.",
        "s_cancel_request": "Your cancellation request – {r}",
        "b_cancel_request": "We've passed your request to cancel on to the restaurant. Your table stays booked until they confirm the cancellation, and we'll email you when they do.",
        "s_cancel_kept": "Your reservation at {r} still stands",
        "b_cancel_kept": "The restaurant couldn't cancel this reservation online. Your table is still booked: please call them to talk about it.",
    },
    "fr": {
        "days": ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"],
        "months": ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"],
        "date_fmt": "{wd} {d} {m}",
        "s_confirmed": "Votre table chez {r} est confirmée", "s_pending": "Nous avons bien reçu votre demande – {r}",
        "s_declined": "Votre demande de réservation chez {r}", "s_cancelled": "Votre réservation chez {r} est annulée",
        "s_changed": "Votre réservation chez {r} a été modifiée",
        "b_confirmed": "Nous nous réjouissons de vous accueillir.",
        "b_pending": "Merci pour votre demande. Le restaurant va la confirmer sous peu ; nous vous écrirons dès que ce sera fait.",
        "b_declined": "Malheureusement, le restaurant ne peut pas accepter votre demande pour cet horaire. Choisissez un autre horaire ou appelez-le.",
        "b_cancelled": "Votre réservation a été annulée. Au plaisir de vous recevoir une autre fois.",
        "b_changed": "Votre réservation a été modifiée. Voici les détails.",
        "s_reminder": "À bientôt chez {r}", "b_reminder": "Un petit rappel de votre réservation. Dites au restaurant si vous venez : un seul clic suffit.",
        "coming": "Oui, nous venons (ou annuler)", "cal": "Le fichier joint ajoute la réservation à votre agenda.", "table_at": "Table chez {r}",
        "hello": "Bonjour {n},", "date": "Date", "time": "Heure", "guests": "Personnes",
        "manage": "Voir, modifier ou annuler votre réservation", "private": "Ce lien est personnel : toute personne qui l'a peut modifier votre réservation.",
        "book_again": "Réserver un autre horaire",
        "special": "À noter : ce jour-là, le restaurant sert un menu spécial, {t}. Vous avez confirmé l'avoir compris en réservant.",
        "notice": "Si vos projets changent, merci d'annuler au moins {h} heures avant votre venue.",
        "s_cancel_request": "Votre demande d'annulation – {r}",
        "b_cancel_request": "Nous avons transmis votre demande d'annulation au restaurant. Votre table reste réservée jusqu'à ce qu'il confirme l'annulation ; nous vous écrirons dès que ce sera fait.",
        "s_cancel_kept": "Votre réservation chez {r} est maintenue",
        "b_cancel_kept": "Le restaurant n'a pas pu annuler cette réservation en ligne. Votre table est toujours réservée : appelez-le pour en parler.",
    },
    "lv": {
        "days": ["pirmdiena", "otrdiena", "trešdiena", "ceturtdiena", "piektdiena", "sestdiena", "svētdiena"],
        "months": ["janvāris", "februāris", "marts", "aprīlis", "maijs", "jūnijs", "jūlijs", "augusts", "septembris", "oktobris", "novembris", "decembris"],
        "date_fmt": "{wd}, {d}. {m}",
        "s_confirmed": "Jūsu galdiņš restorānā {r} ir apstiprināts", "s_pending": "Esam saņēmuši jūsu pieprasījumu – {r}",
        "s_declined": "Par jūsu rezervācijas pieprasījumu restorānā {r}", "s_cancelled": "Jūsu rezervācija restorānā {r} ir atcelta",
        "s_changed": "Jūsu rezervācija restorānā {r} ir mainīta",
        "b_confirmed": "Gaidīsim jūs!",
        "b_pending": "Paldies par pieprasījumu. Restorāns to drīz apstiprinās, un mēs jums uzrakstīsim, tiklīdz tas notiks.",
        "b_declined": "Diemžēl restorāns šajā laikā nevar pieņemt jūsu pieprasījumu. Lūdzu, izvēlieties citu laiku vai piezvaniet.",
        "b_cancelled": "Jūsu rezervācija ir atcelta. Ceram jūs redzēt citreiz.",
        "b_changed": "Jūsu rezervācija ir mainīta. Lūk, informācija.",
        "s_reminder": "Uz drīzu tikšanos restorānā {r}", "b_reminder": "Īss atgādinājums par jūsu galdiņu. Lūdzu, dariet restorānam zināmu, vai nāksiet: pietiek ar vienu klikšķi.",
        "coming": "Jā, mēs nāksim (vai atcelt)", "cal": "Pievienotais fails ieliek rezervāciju jūsu kalendārā.", "table_at": "Galdiņš restorānā {r}",
        "hello": "Labdien, {n}!", "date": "Datums", "time": "Laiks", "guests": "Viesi",
        "manage": "Skatīt, mainīt vai atcelt rezervāciju", "private": "Šī saite ir personīga: ikviens, kam tā ir, var mainīt jūsu rezervāciju.",
        "book_again": "Rezervēt citu laiku",
        "special": "Lūdzu, ņemiet vērā: šajā dienā restorāns piedāvā īpašu ēdienkarti, {t}. Rezervējot jūs apstiprinājāt, ka to saprotat.",
        "notice": "Ja jūsu plāni mainās, lūdzu, atceliet rezervāciju vismaz {h} stundas pirms apmeklējuma.",
        "s_cancel_request": "Jūsu atcelšanas pieprasījums – {r}",
        "b_cancel_request": "Esam nodevuši jūsu atcelšanas pieprasījumu restorānam. Jūsu galdiņš paliek rezervēts, līdz restorāns apstiprinās atcelšanu, un mēs jums uzrakstīsim, tiklīdz tas notiks.",
        "s_cancel_kept": "Jūsu rezervācija restorānā {r} paliek spēkā",
        "b_cancel_kept": "Restorāns nevarēja atcelt šo rezervāciju tiešsaistē. Jūsu galdiņš joprojām ir rezervēts: lūdzu, piezvaniet, lai to pārrunātu.",
    },
    "ru": {
        "days": ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"],
        "months": ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"],
        "date_fmt": "{wd}, {d} {m}",
        "s_confirmed": "Ваш столик в ресторане {r} подтверждён", "s_pending": "Мы получили ваш запрос – {r}",
        "s_declined": "О вашем запросе на бронь в ресторане {r}", "s_cancelled": "Ваша бронь в ресторане {r} отменена",
        "s_changed": "Ваша бронь в ресторане {r} изменена",
        "b_confirmed": "Будем рады вас видеть!",
        "b_pending": "Спасибо за ваш запрос. Ресторан скоро его подтвердит, и мы сразу же вам напишем.",
        "b_declined": "К сожалению, ресторан не может принять ваш запрос на это время. Пожалуйста, выберите другое время или позвоните туда.",
        "b_cancelled": "Ваша бронь отменена. Надеемся увидеть вас в другой раз.",
        "b_changed": "Ваша бронь изменена. Вот новые данные.",
        "s_reminder": "До скорой встречи в ресторане {r}", "b_reminder": "Небольшое напоминание о вашем столике. Пожалуйста, сообщите ресторану, придёте ли вы: достаточно одного нажатия.",
        "coming": "Да, мы придём (или отменить)", "cal": "Прикреплённый файл добавит бронь в ваш календарь.", "table_at": "Столик в ресторане {r}",
        "hello": "Здравствуйте, {n}!", "date": "Дата", "time": "Время", "guests": "Гости",
        "manage": "Посмотреть, изменить или отменить бронь", "private": "Это личная ссылка: любой, у кого она есть, может изменить вашу бронь.",
        "book_again": "Забронировать другое время",
        "special": "Обратите внимание: в этот день ресторан подаёт особое меню, {t}. При бронировании вы подтвердили, что вам это понятно.",
        "notice": "Если ваши планы изменятся, пожалуйста, отмените бронь не позднее чем за {h} ч. до визита.",
        "s_cancel_request": "Ваш запрос на отмену – {r}",
        "b_cancel_request": "Мы передали ресторану ваш запрос на отмену. Столик остаётся за вами, пока ресторан не подтвердит отмену; как только это произойдёт, мы вам напишем.",
        "s_cancel_kept": "Ваша бронь в ресторане {r} остаётся в силе",
        "b_cancel_kept": "Ресторан не смог отменить эту бронь онлайн. Столик по-прежнему за вами: пожалуйста, позвоните в ресторан, чтобы это обсудить.",
    },
}


def _t(lang):
    return TEXT.get(lang) or TEXT["en"]


def fmt_date(d, lang):
    t = _t(lang)
    return t["date_fmt"].format(wd=t["days"][d.weekday()], d=d.day, m=t["months"][d.month - 1])


def _esc(s):
    return str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def origin():
    try:
        return anvil.server.get_app_origin()
    except Exception:
        return ""


def from_address():
    """The address emails come from (Admin -> Email -> Send from; app_settings "email_from"), or "" for Anvil's own
    no-reply address. A real domain with SPF/DKIM (planplate.com through MailerSend, as the old apps did) keeps booking
    emails out of junk folders; it needs the Anvil Email service set to that SMTP server first."""
    try:
        from . import common as C
        return str(C.get_setting("email_from") or "").strip()
    except Exception:
        return ""


def _send(to, subject, text, html, r=None, attachments=None):
    import anvil.email
    kw: dict = {"to": to, "subject": subject, "text": text, "html": html,
                "from_name": ("%s (PlanPlate)" % r["name"]) if r is not None else "PlanPlate"}
    if r is not None and r["email"]:
        kw["reply_to"] = r["email"]
    if attachments:
        kw["attachments"] = attachments
    sender = from_address()
    if sender:
        try:
            anvil.email.send(from_address=sender, **kw)
            return
        except Exception as e:  # the Email service isn't set up for that address yet: Anvil's own address still works
            print("sending from %s failed, using Anvil's address: %s" % (sender, e))
    anvil.email.send(**kw)


def _page(title, paragraphs, facts=None, button=None, footer=""):
    """A plain, elegant HTML email (inline styles only, as mail clients need)."""
    rows = "".join('<p style="margin:0 0 14px;font:15px/1.6 Georgia,serif;color:#1d1b18">%s</p>' % p for p in paragraphs)
    fx = ""
    if facts:
        cells = "".join('<td style="padding:14px 8px;text-align:center;border-top:1px solid #e4ded4;border-bottom:1px solid #e4ded4">'
                        '<div style="font:20px Georgia,serif;color:#1d1b18">%s</div><div style="font:11px Arial,sans-serif;letter-spacing:2px;'
                        'text-transform:uppercase;color:#6f6a62;margin-top:4px">%s</div></td>' % (_esc(v), _esc(k)) for k, v in facts)
        fx = '<table role="presentation" width="100%%" cellspacing="0" style="margin:8px 0 22px"><tr>%s</tr></table>' % cells
    btn = ""
    if button:
        btn = ('<p style="margin:6px 0 18px"><a href="%s" style="display:inline-block;background:#1d1b18;color:#faf8f4;text-decoration:none;'
               'font:14px Arial,sans-serif;padding:13px 24px;border-radius:999px">%s</a></p>' % (_esc(button[1]), _esc(button[0])))
    return ('<div style="background:#f6f3ee;padding:32px 12px"><div style="max-width:520px;margin:0 auto;background:#fffdf9;'
            'border:1px solid #e4ded4;border-radius:12px;padding:32px 30px">'
            '<h1 style="margin:0 0 18px;font:28px/1.2 Georgia,serif;font-weight:normal;color:#1d1b18">%s</h1>%s%s%s'
            '<p style="margin:18px 0 0;font:12px/1.5 Arial,sans-serif;color:#70695e">%s</p></div></div>') % (_esc(title), rows, fx, btn, footer)


def calendar_file(res):
    """The booking as an .ics attachment, in UTC, so it lands at the right hour whatever clock the guest's calendar is on.
    None when the restaurant's time zone can't be read (better no file than a wrong hour)."""
    import anvil
    r = res["restaurant"]
    try:
        from zoneinfo import ZoneInfo
        zone = ZoneInfo(r["timezone"] or "UTC")
    except Exception as e:
        print("no calendar file, time zone:", e)
        return None
    start = datetime.combine(res["date"], time()) + timedelta(minutes=int(res["start_min"] or 0))
    end = start + timedelta(minutes=int(res["duration"] or 120))

    def stamp(d):
        return d.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    def clean(s):
        s = re.sub(r"([\\\\;,])", r"\\\1", str(s or ""))
        return re.sub(r"\s*[\r\n]+\s*", " ", s)
    uid = hashlib.sha256(str(res["token"]).encode()).hexdigest()[:32]  # the token itself is the key to the booking
    t = _t(res["language"] or B.language(r))
    body = "\r\n".join(["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//PlanPlate//Reservations//EN", "BEGIN:VEVENT", "UID:%s@planplate" % uid,
                         "DTSTAMP:" + stamp(B.now_utc()), "SEQUENCE:%d" % len(res["history"] or []),
                         "DTSTART:" + stamp(start.replace(tzinfo=zone)), "DTEND:" + stamp(end.replace(tzinfo=zone)),
                         "SUMMARY:" + clean(t["table_at"].format(r=r["name"])), "LOCATION:" + clean(r["address"]),
                         "END:VEVENT", "END:VCALENDAR", ""])
    return anvil.BlobMedia("text/calendar", body.encode("utf-8"), name="reservation.ics")


def reminder(res):
    """The automatic reminder (Auto.py), some hours before the visit. Raises when it can't be sent: Auto notes it."""
    msg = guest_email(res, "reminder")
    if msg is None:
        raise RuntimeError("no reminder text")
    _send(res["email"], msg[0], msg[1], msg[2], res["restaurant"])


def can_email(res):
    return bool(res["email"]) and res["restaurant"]["emails_on"] is not False


def guest_email(res, event):
    """(subject, text, html) for the guest, or None when there is nothing to send."""
    r = res["restaurant"]
    lang = res["language"] or B.language(r)
    t = _t(lang)
    key = {"created": res["status"], "confirmed": "confirmed", "declined": "declined", "cancelled": "cancelled", "changed": "changed",
           "cancel_request": "cancel_request", "cancel_kept": "cancel_kept", "reminder": "reminder"}.get(event)
    if key not in ("reminder", "confirmed", "pending", "declined", "cancelled", "changed", "cancel_request", "cancel_kept"):
        return None
    if event == "changed" and res["status"] == "pending":
        key = "pending"
    subject = t["s_" + key].format(r=r["name"])
    custom = {"confirmed": r["msg_confirmed"], "pending": r["msg_pending"], "declined": r["msg_declined"]}.get(key) or ""
    paras = [_esc(t["hello"].format(n=res["name"])), _esc(t["b_" + key])] + ([_esc(custom).replace("\n", "<br>")] if custom else [])
    d, start = res["date"], int(res["start_min"] or 0)
    sp_text = ""
    if key not in ("declined", "cancelled") and d is not None:
        sp = B.special_at(B.special_menus(r), d, start)
        if sp is not None:
            name = (sp["title"] or "") + ((" (%s)" % sp["price"]) if sp["price"] else "")
            sp_text = t["special"].format(t=name) + (("\n" + sp["description"]) if sp["description"] else "")
            paras.append("<strong>%s</strong>" % _esc(sp_text).replace("\n", "<br>"))
    notice = ""
    if key in ("confirmed", "changed"):  # reservation_event attaches the file
        paras.append(_esc(t["cal"]))
    if key in ("confirmed", "pending", "changed") and B.rule(r, "cancel_notice_h"):  # Settings -> Cancellations
        notice = t["notice"].format(h=B.rule(r, "cancel_notice_h"))
        if B.rule(r, "cancel_notice_h") == 1:  # a notice of one hour (Russian writes "ч.", right for any number)
            notice = notice.replace("1 hours", "1 hour").replace("1 heures", "1 heure").replace("1 stundas", "1 stundu")
        paras.append(_esc(notice))
    facts = [(t["date"], fmt_date(d, lang)), (t["time"], B.hm(start)), (t["guests"], str(int(res["party"] or 0)))]
    link = origin() + "/#r/" + res["token"]
    if key in ("declined", "cancelled"):
        button, footer = (t["book_again"], origin() + "/#book/" + r["slug"]), ""
    else:
        button, footer = (t["coming"] if key == "reminder" else t["manage"], link), t["private"]
    contact = " · ".join(x for x in (r["address"], r["phone"]) if x)
    news = _news_line(res)  # only for guests on PlanPlate's news list: how to stop it
    foot = "<br>".join(x for x in (_esc(footer), _esc(contact), _link_text(news)) if x)
    html = _page(r["name"], paras, facts, button, foot)
    text = "\n\n".join([t["hello"].format(n=res["name"]), t["b_" + key]] + ([custom] if custom else []) + ([sp_text] if sp_text else []) +
                       ([notice] if notice else []) +
                       ["%s: %s\n%s: %s\n%s: %s" % (facts[0] + facts[1] + facts[2]), "%s:\n%s" % button, footer, contact, news])
    return subject, text.strip(), html


def _news_line(res):
    try:
        from . import GuestNews
        return GuestNews.email_line(res)
    except Exception as e:
        print("news line failed:", e)
        return ""


def _link_text(line):
    """Escape a line and make its web address clickable."""
    out = _esc(line)
    i = out.find("http")
    if i < 0:
        return out
    url = out[i:].split(" ")[0]
    return out.replace(url, '<a href="%s" style="color:#70695e">%s</a>' % (url, url))


def staff_alert(res):
    """(to, subject, text, html) telling the restaurant a booking waits for approval."""
    r = res["restaurant"]
    to = r["notify_email"] or (r["owner"]["email"] if r["owner"] else None)
    if not to:
        return None
    when = "%s at %s" % (fmt_date(res["date"], "en"), B.hm(res["start_min"]))
    subject = "Approval needed: %s, %d guests, %s" % (res["name"], int(res["party"] or 0), when)
    paras = ["A booking at <strong>%s</strong> is waiting for your decision." % _esc(r["name"]),
             _esc(res["review_reason"] or "It needs a manager's approval."),
             "%s · %s · %s" % (_esc(res["name"]), _esc(res["phone"]), _esc(res["email"]))] + (
        ["“%s”" % _esc(res["notes"])] if res["notes"] else [])
    sp = B.special_at(B.special_menus(r), res["date"], int(res["start_min"] or 0)) if res["date"] else None
    if sp is not None:
        paras.append(_esc(B.special_line(sp) + ". The guest confirmed they understand."))
    html = _page("Approval needed", paras, [("Date", fmt_date(res["date"], "en")), ("Time", B.hm(res["start_min"])),
                                            ("Guests", str(int(res["party"] or 0)))],
                 ("Open PlanPlate to approve or decline", origin() + "/"), "Sent by PlanPlate because this booking needs approval.")
    text = "A booking at %s is waiting for your decision.\n\n%s\n\n%s, %s guests, %s\n%s · %s\n%s\n\nOpen PlanPlate: %s/" % (
        r["name"], res["review_reason"] or "", res["name"], int(res["party"] or 0), when, res["phone"] or "", res["email"] or "",
        res["notes"] or "", origin())
    return to, subject, text, html


def booking_alert(res, event):
    """(to, subject, text, html) for the restaurant: a guest booked, changed or cancelled online and nothing waits for
    a decision (Settings -> Emails -> "Email us about every online booking")."""
    r = res["restaurant"]
    to = r["notify_email"] or (r["owner"]["email"] if r["owner"] else None)
    if not to:
        return None
    word = {"created": "New booking", "changed": "Booking changed", "cancelled": "Booking cancelled"}[event]
    when = "%s at %s" % (fmt_date(res["date"], "en"), B.hm(res["start_min"]))
    party = int(res["party"] or 0)
    subject = "%s: %s, %s, %s" % (word, res["name"], "1 guest" if party == 1 else "%d guests" % party, when)
    lead = {"created": "booked a table online. It is confirmed: nothing to do.", "changed": "changed their booking online. These are the new details.",
            "cancelled": "cancelled their booking online. The table is free again."}[event]
    contact = " · ".join(x for x in (res["phone"], res["email"]) if x)
    link = "%s/#reservations/%s/%s" % (origin(), quote(r.get_id(), safe=""), res["date"].isoformat())
    paras = ["<strong>%s</strong> %s" % (_esc(res["name"]), _esc(lead)), _esc(contact)] + (["“%s”" % _esc(res["notes"])] if res["notes"] else [])
    html = _page("%s · %s" % (word, r["name"]), paras, [("Date", fmt_date(res["date"], "en")), ("Time", B.hm(res["start_min"])), ("Guests", str(party))],
                 ("Open that day", link), "You get this for every online booking. Turn it off in Settings, under Emails.")
    text = "%s %s\n\n%s, %d guests\n%s\n%s\n\nOpen that day: %s\n\nTurn these emails off in Settings, under Emails." % (
        res["name"], lead, when, party, contact, res["notes"] or "", link)
    return to, subject, text, html


def reservation_event(res, event, before=None, by_guest=False):
    """event: created | changed | cancelled | confirmed | declined (from Public and Portal). by_guest = the guest did it
    online, so the restaurant may want to hear about it (rule alert_all)."""
    r = res["restaurant"]
    sent = []
    if not (event == "confirmed" and before == "confirmed"):
        from . import Sms
        if Sms.text_guest(res, event):  # never raises: the email below goes out whatever happens here
            sent.append("sms")
    if can_email(res):
        msg = guest_email(res, event)
        if msg and not (event == "confirmed" and before == "confirmed"):
            cal = calendar_file(res) if res["status"] == "confirmed" and event in ("created", "confirmed", "changed") else None
            _send(res["email"], msg[0], msg[1], msg[2], r, attachments=[cal] if cal is not None else None)
            sent.append("guest")
    if event == "cancel_request":
        alert = cancel_alert(res)
        if alert:
            _send(alert[0], alert[1], alert[2], alert[3])
            sent.append("staff")
        return sent
    became_pending = res["status"] == "pending" and (event == "created" or before != "pending")
    if became_pending:
        alert = staff_alert(res)
        if alert:
            _send(alert[0], alert[1], alert[2], alert[3])
            sent.append("staff")
    elif by_guest and event in ("created", "changed", "cancelled") and res["status"] != "pending" and B.rule(r, "alert_all"):
        alert = booking_alert(res, event)
        if alert:
            _send(alert[0], alert[1], alert[2], alert[3])
            sent.append("staff")
    return sent


def cancel_alert(res):
    """(to, subject, text, html): a guest asked to cancel, and staff must process it (close to the visit, or a big party)."""
    r = res["restaurant"]
    to = r["notify_email"] or (r["owner"]["email"] if r["owner"] else None)
    if not to:
        return None
    when = "%s at %s" % (fmt_date(res["date"], "en"), B.hm(res["start_min"]))
    why = (B.history_flags(res)["cancel_request"] or {}).get("why")
    reason = ("Large groups are cancelled by staff (party of %d)." % int(res["party"] or 0)) if why == "big" else \
        "It is less than %d hours before the visit." % B.rule(r, "cancel_review_h")
    late = B.late_cancel(res)
    subject = "Cancellation request: %s, %d guests, %s" % (res["name"], int(res["party"] or 0), when)
    paras = ["%s asked to cancel their booking at <strong>%s</strong>." % (_esc(res["name"]), _esc(r["name"])), _esc(reason)] + (
        ["This is inside your cancellation notice of %d hours." % B.rule(r, "cancel_notice_h")] if late else []) + [
        "The table stays booked until you process it: open Reservations and press Cancel the booking (or Keep it).",
        "%s · %s" % (_esc(res["phone"]), _esc(res["email"]))]
    html = _page("Cancellation request", paras, [("Date", fmt_date(res["date"], "en")), ("Time", B.hm(res["start_min"])),
                                                 ("Guests", str(int(res["party"] or 0)))],
                 ("Open Reservations", "%s/#reservations/%s" % (origin(), r.get_id())), "Sent by PlanPlate.")
    text = "%s asked to cancel their booking (%s, %d guests).\n\n%s\n\nThe table stays booked until you process it in Reservations: %s/#reservations/%s" % (
        res["name"], when, int(res["party"] or 0), reason, origin(), r.get_id())
    return to, subject, text, html


def invite(r, email, role, inviter, link=None):
    """The team invitation. `link` is the personal address that gives the access (common.invite_link): opening it
    and signing in (or creating an account) is what proves this inbox belongs to the person who joins."""
    who = (inviter["display_name"] or inviter["email"]) if inviter else "A colleague"
    role_text = "a manager" if role == "manager" else "a member of staff"
    subject = "%s gave you access to %s on PlanPlate" % (who, r["name"])
    link = link or (origin() + "/")
    paras = ["%s added you to <strong>%s</strong> as %s." % (_esc(who), _esc(r["name"]), role_text),
             "Open the link below, then sign in or create an account: the restaurant appears in your list. "
             "The link is yours alone, so please don't forward this email."]
    html = _page("You're invited", paras, None, ("Join %s" % r["name"], link))
    text = ("%s added you to %s as %s.\n\nOpen this link, then sign in or create an account:\n%s\n\n"
            "The link is yours alone, so please don't forward this email." % (who, r["name"], role_text, link))
    _send(email, subject, text, html)

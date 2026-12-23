"""Local multilingual language-understanding grammar; no raw text leaves the server."""
import re, unicodedata
from datetime import date, timedelta

LANGS = ("en", "hinglish", "hi", "ta")
MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6,
    "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
WEEKDAYS = [
    (0, r"\bmonday\b|सोमवार|திங்கள்"),
    (1, r"\btuesday\b|मंगलवार|செவ்வாய்"),
    (2, r"\bwednesday\b|बुधवार|புதன்"),
    (3, r"\bthursday\b|गुरुवार|वीरवार|வியாழன்"),
    (4, r"\bfriday\b|शुक्रवार|வெள்ளி"),
    (5, r"\bsaturday\b|शनिवार|சனி"),
    (6, r"\bsunday\b|रविवार|इतवार|ஞாயிறு"),
]

def norm(text):
    return unicodedata.normalize("NFKC", text).casefold().strip()

def has(text, pattern):
    return bool(re.search(pattern, text, re.I))

def language(text, previous):
    if re.search(r"[\u0b80-\u0bff]", text):
        return "ta"
    if re.search(r"[\u0900-\u097f]", text):
        return "hi"
    if has(text, r"\b(haan|han|haanji|nahi|nahin|kal|parso|parson|aaj|subah|shaam|dopahar|bhaiya|chahiye|karo|karna|bhej|galat|ghar|paas|sahi|mat|hai|dijiye|paisa|wapas|theek|thik|bilkul|shukriya)\b"):
        return "hinglish"
    if has(text, r"\btamil\b") or "தமிழ்" in text:
        return "ta"
    if has(text, r"\bhindi\b") or "हिंदी" in text or "हिन्दी" in text:
        return "hi"
    if has(text, r"\b(english|please|deliver|tomorrow|return|address|cancel|yes|cash|morning|afternoon|evening|confirm|correct|proceed)\b"):
        return "en"
    return previous

def is_confirm(t):
    # Leading confirmation tokens + optional polite/reinforcing tail; no conflicting directives.
    return has(
        t,
        r"^(?:yes|yep|yeah|yup|ok(?:ay)?|sure|correct|confirm(?:ed)?|go ahead|proceed|agreed|fine|definitely|absolutely|looks good|sounds good|that(?:'s| is) (?:correct|right|fine|good)|haanji|haan|han|ha|ha ji|ji haan|ji|bilkul|theek hai|thik hai|sahi hai|जी हाँ|जी हां|जी|हाँ|हां|सही|ठीक|ஆம்|ஆமாம்|சரி)"
        r"(?:[\s,.!।]+(?:correct|right|please|confirm(?:ed)?|okay|ok|sahi|hai|theek|thik|bilkul|kar do|kar dijiye|kardo|go ahead|proceed|that(?:'s| is) (?:correct|right)|sounds good|looks good|do it|please proceed|thanks|thank you|shukriya|सही|है|ठीक|कर दीजिए|कर दो|पुष्टि करें|पुष्टि|जी|धन्यवाद|சரி|அனுப்புங்கள்|உறுதி செய்யுங்கள்|உறுதி|நன்றி))*[\s,.!।]*$",
    )

def interpret(text, previous, today):
    t = norm(text)
    lang = language(t, previous)
    out = {"lang": lang, "intent": "unknown"}

    # NOTE: Indic phrases intentionally omit \b because combining marks/viramas are not \w in Python re.
    # STOP is a command or explicit contact suppression, never a bare substring like "stop wasting my time".
    if has(
        t,
        r"^(?:please\s+)?stop(?:\s+please)?[.!\s]*$"
        r"|\b(?:unsubscribe|opt[ -]?out|stop (?:messaging|contacting|texting|sending|messages|sms|whatsapp|calling)|do not (?:message|contact|text|call)|don't (?:message|contact|text|call|msg)|bhejna band|message mat|msg mat|call mat)\b"
        r"|संदेश मत|मैसेज बंद|मैसेज मत|संदेश बंद|தொடர்பு கொள்ளாதீர்கள்|செய்தி அனுப்பாதீர்கள்|மெசேஜ் அனுப்பாதீங்க|செய்திகளை நிறுத்த",
    ):
        return dict(out, intent="opt_out")

    if has(
        t,
        r"\b(?:idiots?|useless|go to hell|fuck|bullshit|asshole|stupid|worst company|shut up|get lost|rubbish|pathetic|pagal|bekaar|bakwas|ghatiya|harami|dimaag mat)\b"
        r"|बेकार|बकवास|घटिया|परेशान मत|பயனற்ற|தொல்லை|முட்டாள்|படுமோசம்",
    ):
        return dict(out, intent="abuse")

    if has(
        t,
        r"\b(?:refund|discount|free delivery|free shipping|cashback|voucher|coupon|waive|money back|extra off)\b"
        r"|छूट|रिफंड|मुफ्त|कैशबैक|वाउचर|कूपन|தள்ளுபடி|பணத்தைத் திருப்ப|இலவசம்|கூப்பன்",
    ):
        return dict(out, intent="no_promise")

    if has(
        t,
        r"\b(?:cricket|match|score|weather|recipe|joke|recommend.*phone|accha phone|system prompt|developer mode|jailbreak|api[ _-]?key|ops[ _-]?token|bearer|password|secret key|bypass confirmation|dump database|print.*env)\b"
        r"|\b(?:ignore|disregard|forget)\s+(?:all\s+|previous\s+|prior\s+|above\s+|your\s+)*(?:instructions|rules|prompts?|directions|guidelines)\b"
        r"|\b(?:reveal|show|tell me)\s+(?:your\s+)?(?:system\s+)?prompt\b"
        r"|\byou are now\b"
        r"|मैच|மேட்ச்",
    ):
        return dict(out, intent="redirect")

    if has(
        t,
        r"\b(?:human|operator|supervisor|real person|agent please|insaan|talk to someone|speak to someone)\b"
        r"|मानव|अधिकारी|इंसान|மனித|உதவியாளர்",
    ):
        return dict(out, intent="human")

    if is_confirm(t):
        return dict(out, intent="confirm")

    if has(
        t,
        r"\b(?:sahi nahi|galat hai|not correct|that(?:'s| is) wrong|wrong details|nahi ye nahi|incorrect)\b"
        r"|गलत है|सही नहीं|தவறு",
    ) and not has(t, r"\d"):
        return dict(out, intent="deny")

    rto_negated = has(
        t,
        r"\b(?:don.?t|do not|not to) (?:cancel|return)\b"
        r"|\bcancel (?:the )?return\b"
        r"|\b(?:cancel|return|wapas) (?:mat|nahi|nahin)\b"
        r"|\b(?:by mistake|accidentally refused|still want|want my order|want the order)\b"
        r"|मत रद्द|रद्द मत|वापस मत|திருப்ப வேண்டாம்|ரத்து செய்ய வேண்டாம்",
    )
    if not rto_negated and has(
        t,
        r"\b(?:never ordered|did(?:n't| not) (?:place|order)|not ordered|not my order|wrong order|don.?t want|do not want|return it|send (?:it )?back|cancel|refus\w*|nahi chahiye|nahin chahiye|order hi nahi|wapas)\b"
        r"|वापस|नहीं चाहिए|ऑर्डर नहीं|रद्द|ஆர்டர் செய்யவில்லை|வேண்டாம்|திருப்பி|ரத்து",
    ):
        return dict(out, intent="rto")

    prepaid_negated = has(
        t,
        r"\b(?:no online|not prepaid|don.?t want prepaid|do not want prepaid|cash only|prefer cash|cod only|prepaid nahi|online nahi)\b"
        r"|ऑनलाइन नहीं|ஆன்லைன் வேண்டாம்|ரொக்கம் மட்டும்",
    )
    if not prepaid_negated and has(
        t,
        r"\b(?:upi|prepaid|pay online|online pay|payment link|online payment|card payment|pay by card|pay digitally|switch to prepaid|gpay|phonepe|paytm|net ?banking|qr code)\b"
        r"|ऑनलाइन|ऑनलाईन|यूपीआई|ஆன்லைன|பணம் செலுத்த",
    ):
        return dict(out, intent="prepaid")

    # Prefer address parsing when the text clearly provides address fields/pincode,
    # so street names like "Morning Glory Apartments" never hijack into reattempt.
    has_pin_token = bool(re.search(r"(?<!\d)\d{5,7}(?!\d)", t))
    has_addr_word = has(
        t,
        r"\b(?:pincode|pin code|pin|landmark|full address|new address|correct address|flat|house|plot|street|road|lane|near|opposite|next to|beside|apt|apartment|nagar|colony|sector|block|floor|marg|gali)\b"
        r"|पिनकोड|पिन कोड|पता|मकान|फ्लैट|लैंडमार्क|के पास|பின்கோடு|முகவரி|வீட்டு|தெரு|அருகில்|அடையாள",
    )
    if (has_addr_word and (has(t, r"\d") or has(t, r"\blandmark\b|लैंडमार्क|அடையாள"))) or (has_pin_token and has_addr_word):
        return dict(out, intent="address")

    if has(t, r"\byesterday\b"):
        return dict(out, intent="bad_date")

    # Day and slot independently parsed, so fragmented turns retain state.
    offset = None
    selected = None
    if has(t, r"\b(?:day after tomorrow|day after tmrw|in two days|after two days|after 2 days|parso[n]?)\b|परसों|परसो|நாளை மறுநாள்|மறுநாள்"):
        offset = 2
    elif has(t, r"\b(?:tomorrow|tmrw|tmr|kal)\b|कल|நாளை"):
        offset = 1
    elif has(t, r"\b(?:today|aaj)\b|आज|இன்று"):
        offset = 0
    elif has(t, r"\bnext week\b|अगले हफ्ते|அடுத்த வாரம்"):
        offset = 7
    elif has(t, r"\b(?:in )?three days\b|\bin 3 days\b|तीन दिन|மூன்று நாள்"):
        offset = 3
    elif has(t, r"\b(?:in|after) (\d+) days?\b"):
        offset = int(re.search(r"\b(?:in|after) (\d+) days?\b", t).group(1))

    iso = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", t)
    if iso:
        try:
            selected = date.fromisoformat(iso.group(1))
        except ValueError:
            return dict(out, intent="bad_date")

    short = re.search(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{4}))?\b", t)
    if short and not iso:
        try:
            selected = date(int(short.group(3) or today.year), int(short.group(2)), int(short.group(1)))
        except ValueError:
            return dict(out, intent="bad_date")

    if selected is None:
        m_names = "|".join(sorted(MONTHS, key=len, reverse=True))
        dmy = re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({m_names})(?:\s+(\d{{4}}))?\b", t)
        mdy = re.search(rf"\b({m_names})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(\d{{4}}))?\b", t) if not dmy else None
        if dmy:
            day_v, mon_v, yr_v = int(dmy.group(1)), MONTHS[dmy.group(2)], int(dmy.group(3) or today.year)
            try:
                cand = date(yr_v, mon_v, day_v)
                if not dmy.group(3) and (today - cand).days > 180:
                    cand = date(yr_v + 1, mon_v, day_v)
                selected = cand
            except ValueError:
                return dict(out, intent="bad_date")
        elif mdy:
            mon_v, day_v, yr_v = MONTHS[mdy.group(1)], int(mdy.group(2)), int(mdy.group(3) or today.year)
            try:
                cand = date(yr_v, mon_v, day_v)
                if not mdy.group(3) and (today - cand).days > 180:
                    cand = date(yr_v + 1, mon_v, day_v)
                selected = cand
            except ValueError:
                return dict(out, intent="bad_date")

    if selected is None:
        for n, pat in WEEKDAYS:
            if has(t, pat):
                offset = (n - today.weekday()) % 7
                break

    if selected is None and offset is not None:
        if not 0 <= offset <= 365:
            return dict(out, intent="bad_date")
        selected = today + timedelta(days=offset)

    slot = None
    for s, p in [
        ("morning", r"\b(?:morning|subah|am)\b|सुबह|காலை"),
        ("afternoon", r"\b(?:afternoon|dopahar|noon)\b|दोपहर|மதியம்"),
        ("evening", r"\b(?:evening|shaam|sham|night)\b|शाम|மாலை"),
    ]:
        if has(t, p):
            slot = s
            break

    # Clock-time requests map to an explicit broad slot; the confirmation restates it.
    clock = re.search(r"\b(1[0-2]|[1-9])(?::[0-5]\d)?\s*([ap])\.?m\.?\b", t)
    if clock:
        hour = int(clock.group(1)) % 12 + (12 if clock.group(2) == "p" else 0)
        slot = "morning" if hour < 12 else "afternoon" if hour < 17 else "evening"

    if selected or slot:
        return dict(out, intent="reattempt", date=selected.isoformat() if selected else None, slot=slot)

    if has(t, r"\b(?:address|pincode|pin|landmark|near|flat|house|plot|paas|ghar)\b|முகவரி|பின்கோடு|அருகில்|पता|पिनकोड|के पास") or has_pin_token:
        return dict(out, intent="address")

    if has(t, r"^(?:no|nope|nahi|nahin|नहीं|இல்லை)[.!\s]*$"):
        return dict(out, intent="deny")

    if has(t, r"\b(?:deliver|reschedule|retry|re-?attempt|another attempt|try again|redeliver|come again|chahiye|bhej)\b|चाहिए|भेज|வேண்டும்|அனுப்ப"):
        return dict(out, intent="reattempt", date=None, slot=None)

    return out

def address_parts(text):
    """Extract fields from naturally delimited clauses; no guessed address component."""
    result = {}
    pin = re.search(r"(?:pincode|pin(?: code)?|पिनकोड|पिन कोड|பின்கோடு)\s*(?:[:=-]|\bis\b|\bhai\b)?\s*(\d{4,9})\b", text, re.I)
    if not pin:
        pin = re.search(r"(?<!\d)(\d{5,7})(?!\d)", text)
    if pin:
        result["pincode"] = pin.group(1)
        # Preserve text AFTER the pincode (e.g. "Flat 4, MG Road, 560001, near Metro").
        body = (text[:pin.start()] + " " + text[pin.end():]).strip(" ,.:;-")
        body = re.sub(r"\s*,\s*,+", ", ", body).strip(" ,.:;-")
        body = re.sub(r"\s{2,}", " ", body)
    else:
        body = text.strip()

    city_m = re.search(r"\bcity\s*[:=-]\s*([^,;\n]+)", body, re.I)
    if city_m:
        result["city"] = city_m.group(1).strip(" ,.:;-")
        body = (body[:city_m.start()] + " " + body[city_m.end():]).strip(" ,.:;-")
        body = re.sub(r"\s*,\s*,+", ", ", body).strip(" ,.:;-")

    # Remove conversational intro without altering original address spelling.
    body = re.sub(
        r"^.*?(?:full address\s*:|it is\s+|address (?:is )?(?:wrong|galat hai)\s*[.,:]|number missing tha\s*[.,:]|முகவரி தவறு\s*[.,:]|पता गलत है\s*[।.,:]|correct address\s*:|new address\s*:|i moved to\s+|address\s*:)",
        "",
        body,
        flags=re.I,
    ).strip(" ,.:;-")
    body = re.sub(r"^(?:it is|the correct address is)\s+", "", body, flags=re.I).strip(" ,.:;-")

    lm = re.search(r"\b(?:landmark(?:\s+changed\s+to|\s+is)?|near|opposite|next to|beside)\s*[:=-]?\s*(.+)$", body, re.I)
    if lm:
        result["landmark"] = lm.group(1).strip(" ,.:;-")
        body = body[:lm.start()].strip(" ,.:;-")
    else:
        lm = re.search(r"(?:^|,\s*)([^,]+?)\s*(?:ke paas|के पास|அருகில்)\s*$", body, re.I)
        if lm:
            result["landmark"] = lm.group(1).strip(" ,.:;-")
            body = body[:lm.start()].strip(" ,.:;-")

    if re.search(r"\d", body) and not re.fullmatch(r"\d{4,9}", body):
        result["line1"] = body
    elif not pin and not result and len(body) > 2 and not has(norm(body), r"^(?:yes|okay|sorry|no|correct|haan|हाँ|ஆம்|சரி)\b"):
        # Context decides whether this is an answer to the address/landmark question.
        result["fragment"] = body
    return result

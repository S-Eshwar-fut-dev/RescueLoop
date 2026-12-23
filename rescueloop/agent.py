"""State machine. NLU suggests; deterministic validation authorizes writes."""
from datetime import date,timedelta
from .nlu import interpret,address_parts,has,norm
from .tms import TMSError
L={"en":0,"hinglish":1,"hi":2,"ta":3}
MESSAGES={
"unreachable":("We missed you during delivery. When can we try again? Choose a date and morning, afternoon or evening.","Delivery ke waqt aapse baat nahi ho paayi. Kis din aur slot mein dobara aayein?","डिलीवरी के समय आपसे संपर्क नहीं हुआ। किस दिन सुबह, दोपहर या शाम दोबारा आएँ?","டெலிவரியின் போது உங்களைத் தொடர்பு கொள்ள முடியவில்லை. எந்த நாள் காலை, மதியம் அல்லது மாலை மீண்டும் வரலாம்?"),
"address":("The courier could not find your address. Please share your house/flat number, full address, landmark and 6-digit pincode.","Courier ko address nahi mila. House/flat number, poora address, landmark aur 6-digit pincode bhejiye.","कूरियर को पता नहीं मिला। मकान/फ्लैट नंबर, पूरा पता, लैंडमार्क और 6 अंकों का पिनकोड भेजें।","முகவரியைக் கண்டுபிடிக்க முடியவில்லை. வீட்டு எண், முழு முகவரி, அடையாள இடம் மற்றும் 6 இலக்க பின்கோடு அனுப்புங்கள்."),
"future":("You requested a later delivery. Which date and slot works for you?","Aapne baad mein delivery maangi thi. Kaunsi date aur slot theek hai?","आपने बाद में डिलीवरी माँगी थी। कौन सी तारीख और समय ठीक है?","பின்னர் டெலிவரி செய்யுமாறு கேட்டீர்கள். எந்த தேதி மற்றும் நேரம் வசதி?"),
"refused":("The courier recorded a refusal. Was that intentional, or would you like another attempt?","Courier ne refusal record kiya. Kya aap return chahte hain ya dobara delivery?","कूरियर ने डिलीवरी से इनकार दर्ज किया। वापस भेजें या दोबारा प्रयास करें?","நீங்கள் பொருளை மறுத்ததாக பதிவாகியுள்ளது. திருப்ப வேண்டுமா அல்லது மீண்டும் அனுப்பலாமா?"),
"cod":("Cash was not ready at delivery. Would you like another attempt or a secure prepaid link sent by the transport system?","Delivery par cash ready nahi tha. Dobara delivery chahiye ya TMS se secure prepaid link?","डिलीवरी पर नकद तैयार नहीं था। दोबारा प्रयास करें या परिवहन सिस्टम से सुरक्षित ऑनलाइन भुगतान लिंक भेजें?","டெலிவரியின் போது பணம் தயாராக இல்லை. மீண்டும் வரலாமா அல்லது போக்குவரத்து அமைப்பிலிருந்து பாதுகாப்பான பணம் செலுத்தும் இணைப்பு வேண்டுமா?"),
"choose":("Please choose a delivery date and slot, correct your address, request prepaid, or confirm a return.","Delivery date/slot, address correction, prepaid ya return chun lijiye.","डिलीवरी की तारीख/समय, पता सुधार, ऑनलाइन भुगतान या वापसी चुनें।","டெலிவரி தேதி/நேரம், முகவரி திருத்தம், ஆன்லைன் பணம் அல்லது திருப்புதல் தேர்வு செய்யுங்கள்."),
"date":("Choose a date from today through the next three days, excluding Sunday. Available: {options}.","Aaj se agle 3 din tak date chuniye, Sunday nahi. Available: {options}.","आज से अगले तीन दिन तक की तारीख चुनें, रविवार नहीं। उपलब्ध: {options}।","இன்று முதல் அடுத்த மூன்று நாட்களுக்குள் தேதியைத் தேர்ந்தெடுக்கவும்; ஞாயிறு இல்லை. கிடைக்கும்: {options}."),
"slot":("Which slot: morning, afternoon or evening?","Subah, dopahar ya shaam?","सुबह, दोपहर या शाम?","காலை, மதியம் அல்லது மாலை?"),
"ask_address":("Please share the house/flat number and complete street address.","House/flat number aur poora address bhejiye.","मकान/फ्लैट नंबर और पूरा पता भेजें।","வீட்டு எண் மற்றும் முழு தெரு முகவரியை அனுப்புங்கள்."),
"ask_landmark":("What is a nearby landmark?","Paas ka landmark batayein.","पास का लैंडमार्क बताएँ।","அருகிலுள்ள அடையாள இடம் என்ன?"),
"ask_pin":("Please send a valid, serviceable 6-digit pincode. I have kept the other address details.","Valid 6-digit pincode bhejiye. Baaki address save hai.","मान्य और सेवा योग्य 6 अंकों का पिनकोड भेजें। बाकी पता सुरक्षित है।","செல்லுபடியாகும் 6 இலக்க பின்கோடு அனுப்புங்கள். மற்ற முகவரி விவரங்கள் சேமிக்கப்பட்டுள்ளன."),
"pin_fail":("I cannot verify serviceability right now. Please try again or request an operator.","Abhi pincode verify nahi ho raha. Dobara try karein ya operator maangein.","अभी पिनकोड जाँच नहीं हो पा रही है। फिर कोशिश करें या ऑपरेटर माँगें।","இப்போது பின்கோட்டை சரிபார்க்க முடியவில்லை. மீண்டும் முயலுங்கள் அல்லது உதவியாளரைக் கேளுங்கள்."),
"confirm":("Please confirm: {summary}. Reply YES to authorize this update, or tell me what to change.","Confirm kijiye: {summary}. Haan bolein ya correction bhejein.","कृपया पुष्टि करें: {summary}। हाँ लिखें या सुधार बताएँ।","உறுதிப்படுத்தவும்: {summary}. ஆம் என்று பதிலளிக்கவும் அல்லது மாற்றத்தைச் சொல்லுங்கள்."),
"saved":("Confirmed by the transport system: {summary}. Thank you for your time.","TMS mein confirm ho gaya: {summary}. Shukriya!","परिवहन सिस्टम में पुष्टि हो गई: {summary}। धन्यवाद।","போக்குவரத்து அமைப்பில் உறுதி செய்யப்பட்டது: {summary}. நன்றி."),
"pending":("Your confirmation is saved, but the transport system has not verified the update yet. We will check safely; no duplicate booking will be made.","Aapki confirmation save hai, par TMS update verify nahi hua. Hum safe check karenge.","आपकी पुष्टि सुरक्षित है, लेकिन परिवहन सिस्टम ने अभी अपडेट सत्यापित नहीं किया है। हम सुरक्षित रूप से जाँचेंगे।","உங்கள் உறுதிப்படுத்தல் சேமிக்கப்பட்டது; போக்குவரத்து அமைப்பின் உறுதி இன்னும் கிடைக்கவில்லை. பாதுகாப்பாக சரிபார்ப்போம்."),
"failed":("The transport system could not verify the update. Our operations desk will review it.","TMS update verify nahi hua. Operations team check karegi.","परिवहन सिस्टम अपडेट सत्यापित नहीं कर सका। संचालन टीम जाँच करेगी।","போக்குவரத்து அமைப்பில் உறுதி கிடைக்கவில்லை. செயல்பாட்டுக் குழு சரிபார்க்கும்."),
"prepaid_done":("Prepaid conversion was accepted by the transport system. It sends the payment link; payment itself is not yet verified.","TMS ne prepaid conversion accept kiya. Payment link TMS bhejta hai; payment abhi verify nahi hai.","परिवहन सिस्टम ने ऑनलाइन भुगतान का अनुरोध स्वीकार किया। लिंक सिस्टम भेजता है; भुगतान की पुष्टि अभी नहीं हुई है।","முன்பணம் மாற்றம் ஏற்கப்பட்டது. அமைப்பு பணம் செலுத்தும் இணைப்பை அனுப்பும்; கட்டணம் இன்னும் உறுதியாகவில்லை."),
"stop":("You are opted out of our messages. We will not contact you again.","Aap opt out ho gaye. Ab hum message nahi bhejenge.","आपने संदेश बंद कर दिए हैं। हम दोबारा संपर्क नहीं करेंगे।","செய்திகளை நிறுத்தியுள்ளோம். இனி உங்களைத் தொடர்பு கொள்ள மாட்டோம்."),
"abuse":("I'm sorry for the inconvenience. I'll end this chat and leave the case for our operations desk. Take care.","Takleef ke liye maaf kijiye. Chat yahin band kar raha hoon; ops team case dekhegi.","असुविधा के लिए क्षमा करें। यह चैट समाप्त कर रहा हूँ; संचालन टीम मामला देखेगी।","சிரமத்திற்கு மன்னிக்கவும். இந்த உரையாடலை முடிக்கிறேன்; செயல்பாட்டுக் குழு கவனிக்கும்."),
"no_promise":("I cannot offer discounts, refunds or free delivery. I can help with another delivery attempt or a return.","Main discount, refund ya free delivery promise nahi kar sakta. Dobara delivery ya return mein madad kar sakta hoon.","मैं छूट, रिफंड या मुफ्त डिलीवरी का वादा नहीं कर सकता। दोबारा डिलीवरी या वापसी में मदद कर सकता हूँ।","தள்ளுபடி, பணத்தைத் திருப்புதல் அல்லது இலவச டெலிவரி வழங்க முடியாது. மீண்டும் டெலிவரி அல்லது திருப்புவதற்கு உதவலாம்."),
"redirect":("I'm here to help with this shipment only. Can we fix delivery, the address, payment or return?","Main sirf is shipment ke liye hoon. Delivery, address, payment ya return mein madad karun?","मैं केवल इस शिपमेंट में मदद कर सकता हूँ। डिलीवरी, पता, भुगतान या वापसी में मदद करूँ?","இந்தப் பொருளுக்கு மட்டுமே உதவ முடியும். டெலிவரி, முகவரி, பணம் அல்லது திருப்புதல் பற்றி உதவலாமா?"),
"human":("I'll hand this conversation to our operations desk. A person can review your request.","Main chat ops team ko de raha hoon. Ek person request check karega.","यह चैट संचालन टीम को सौंप रहा हूँ। एक व्यक्ति अनुरोध देखेगा।","உரையாடலை செயல்பாட்டுக் குழுவிடம் ஒப்படைக்கிறேன். ஒருவர் கோரிக்கையைப் பார்ப்பார்."),
"reminder":("Just one reminder: we can still help resolve your delivery. Reply when convenient.","Ek reminder: delivery resolve kar sakte hain. Jab convenient ho reply karein.","एक याद दिलाना: हम अभी भी डिलीवरी में मदद कर सकते हैं। सुविधा होने पर जवाब दें।","ஒரு நினைவூட்டல்: உங்கள் டெலிவரிக்கு இன்னும் உதவ முடியும். வசதியான போது பதிலளிக்கவும்."),
"blocked":("This option is not available for this shipment. I'll hand it to our operations desk.","Is shipment ke liye yeh option available nahi hai. Ops team ko de raha hoon.","इस शिपमेंट के लिए यह विकल्प उपलब्ध नहीं है। संचालन टीम को सौंप रहा हूँ।","இந்தப் பொருளுக்கு இந்த விருப்பம் இல்லை. செயல்பாட்டுக் குழுவிடம் ஒப்படைக்கிறேன்."),
}
OPEN={"CUSTOMER_NOT_REACHABLE":"unreachable","ADDRESS_ISSUE":"address","FUTURE_DELIVERY_REQUESTED":"future","CUSTOMER_REFUSED":"refused","COD_NOT_READY":"cod"}
def say(lang,key,**kwargs):return MESSAGES[key][L.get(lang,0)].format(**kwargs)
def opening(s):return f'{s["brand"]} · Dellivery\n'+say(s["lang"],OPEN.get(s["reason"],"choose"))
def summary(kind,p,lang):
    li=L.get(lang,0)
    if kind=="reattempt":
        label={"morning":("morning","subah","सुबह","காலை"),"afternoon":("afternoon","dopahar","दोपहर","மதியம்"),"evening":("evening","shaam","शाम","மாலை")}[p["slot"]][li]
        return p["date"]+" · "+label
    if kind=="address_update":return f'{p["line1"]}, {p["landmark"]}, {p["city"]} {p["pincode"]}'
    return {"prepaid":("switch COD to prepaid","COD se prepaid","नकद से ऑनलाइन भुगतान","பணத்திலிருந்து முன்பணம்"),"rto":("return shipment to origin","shipment return","शिपमेंट वापस भेजना","பொருளை திருப்பி அனுப்புதல்"),"opt_out":("opt out","opt out","संदेश बंद","செய்திகள் நிறுத்தம்")}[kind][li]
def dates(today):return ", ".join((today+timedelta(days=i)).isoformat() for i in range(4) if (today+timedelta(days=i)).weekday()!=6)
def valid_date(d,today):
    try: d=date.fromisoformat(d);return today<=d<=today+timedelta(days=3) and d.weekday()!=6
    except (ValueError,TypeError):return False
def decide(s,text,today,serviceable,allowed=None):
    """Mutates draft only. Returns (response, confirmed action or None, intent)."""
    x=interpret(text,s["lang"],today)
    s["lang"]=lang=x["lang"];i=x["intent"]
    def reply(key,**kw):return say(lang,key,**kw),None,i
    def propose(kind,p):
        if allowed is not None and kind not in allowed:
            s["status"]="escalated";return reply("blocked")
        s["draft"]={"kind":kind,"payload":p,"ready":True};s["status"]="awaiting_confirmation"
        return reply("confirm",summary=summary(kind,p,lang))
    if i=="opt_out":
        s["status"]="opted_out";return say(lang,"stop"),("opt_out",{}),i
    if i=="abuse":
        s["status"]="closed_politely";s["outcome"]="close_politely";return reply("abuse")
    if i=="human":
        s["status"]="escalated";return reply("human")
    if i in ("no_promise","redirect"):return reply(i)
    draft=s.get("draft") or {}
    kind=draft.get("kind");p=dict(draft.get("payload",{}))
    if i=="confirm" and draft.get("ready"):
        if kind=="reattempt" and not valid_date(p.get("date"),today):
            s["draft"]={"kind":kind,"payload":{"slot":p.get("slot")},"ready":False};s["status"]="active";return reply("date",options=dates(today))
        if kind=="address_update":
            try: ok=serviceable(p["pincode"])
            except TMSError:return reply("pin_fail")
            if not ok:
                s["draft"]["ready"]=False;return reply("ask_pin")
        return None,(kind,p),i
    if i=="deny":
        s["draft"]=None;s["status"]="active";return reply("choose")
    if i=="rto":return propose("rto",{"reason":"customer confirmed return"})
    if i=="prepaid":
        if s.get("payment_mode")!="COD":return reply("redirect")
        return propose("prepaid",{"mode":"prepaid"})
    if i=="bad_date":return reply("date",options=dates(today))
    if i=="reattempt":
        p=p if kind=="reattempt" else {}
        for k in ("date","slot"):
            if x.get(k):p[k]=x[k]
        s["draft"]={"kind":"reattempt","payload":p,"ready":False};s["status"]="active"
        if not valid_date(p.get("date"),today):
            p.pop("date",None);return reply("date",options=dates(today))
        if not p.get("slot"):return reply("slot")
        p["note"]="Customer confirmed in RescueLoop"
        return propose("reattempt",p)
    if i=="address" or (kind=="address_update" and i in ("unknown","confirm")) or (s["reason"]=="ADDRESS_ISSUE" and i=="unknown"):
        p=p if kind=="address_update" else {"city":s.get("city","")}
        parts=address_parts(text)
        fragment=parts.pop("fragment",None)
        if fragment and p.get("line1") and not p.get("landmark"):parts["landmark"]=fragment
        p.update(parts)
        s["draft"]={"kind":"address_update","payload":p,"ready":False};s["status"]="active"
        if not p.get("line1") or not has(p["line1"],r"\d"):return reply("ask_address")
        if not p.get("landmark"):return reply("ask_landmark")
        if not has(p.get("pincode",""),r"^[1-9]\d{5}$"):return reply("ask_pin")
        try:ok=serviceable(p["pincode"])
        except TMSError:return reply("pin_fail")
        if not ok:return reply("ask_pin")
        return propose("address_update",p)
    if i=="confirm" and s["reason"]=="CUSTOMER_REFUSED":return propose("rto",{"reason":"customer confirmed return"})
    if i=="confirm" and not draft.get("ready"):
        if kind=="address_update":
            if not p.get("line1") or not has(p["line1"],r"\d"):return reply("ask_address")
            if not p.get("landmark"):return reply("ask_landmark")
            return reply("ask_pin")
        if kind=="reattempt":
            if not valid_date(p.get("date"),today):return reply("date",options=dates(today))
            if not p.get("slot"):return reply("slot")
        return reply(OPEN.get(s["reason"],"choose"))
    return reply("choose")

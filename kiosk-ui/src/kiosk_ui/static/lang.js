// Languages on the kiosk screen: which one the visitor is using, the screen's own words in it, the language buttons,
// and the notice shown while the receptionist is away.
"use strict";

// The words the SCREEN itself uses (buttons, prompts), written out in each language. Answers are not here: they come
// from the receptionist service already in the visitor's language. These were written by an AI assistant, not by native
// speakers: have a speaker of each language read them once (and fix them here).
const Lang = (() => {
  const UI = {
    en: {
      explore: "Browse every room, lift and washroom on this floor",
      welcome: "Welcome to the eighth floor.", often: "People often ask",
      placeholder: "Type your question, or tap the microphone", think: "Let me check", understood: "I understood:",
      human: "Call the receptionist", newvisitor: "Start over", map: "Floor map", showWay: "Show me the way",
      calling: "Calling the receptionist…", reception: "Reception desk", told: "The receptionist has been told and will help you shortly.",
      greeting: "Hello, and welcome to the eighth floor of Central Block! I'm your AI receptionist. I can tell you where a faculty member sits, when you can meet them, or how to find a room. Just tap the microphone and ask me.",
      chips: ["Where is Dr Nisha Varghese's cabin?", "Is Dr Deepa V Jose free on Friday?", "Where is room 877?", "Who teaches DSA?"],
    },
    hi: {
      explore: "इस मंज़िल के सभी कमरे, लिफ़्ट और शौचालय देखें",
      welcome: "आठवीं मंज़िल पर आपका स्वागत है।", often: "लोग अक्सर पूछते हैं",
      placeholder: "अपना प्रश्न लिखें, या माइक्रोफ़ोन दबाएँ", think: "मैं देखती हूँ", understood: "मैंने समझा:",
      human: "रिसेप्शनिस्ट को बुलाएँ", newvisitor: "फिर से शुरू करें", map: "मंज़िल का नक्शा", showWay: "रास्ता दिखाएँ",
      calling: "रिसेप्शनिस्ट को बुला रही हूँ…", reception: "रिसेप्शन डेस्क", told: "रिसेप्शनिस्ट को सूचित कर दिया गया है, वे जल्दी आपकी मदद करेंगे।",
      greeting: "नमस्ते, सेंट्रल ब्लॉक की आठवीं मंज़िल पर आपका स्वागत है! मैं आपकी एआई रिसेप्शनिस्ट हूँ। मैं बता सकती हूँ कि कोई शिक्षक कहाँ बैठते हैं, उनसे कब मिल सकते हैं, या कोई कमरा कैसे ढूँढें। बस माइक्रोफ़ोन दबाकर पूछिए।",
      chips: ["डॉ. निशा वर्गीस का केबिन कहाँ है?", "क्या डॉ. दीपा वी जोस शुक्रवार को खाली हैं?", "कमरा 877 कहाँ है?", "डीएसए कौन पढ़ाता है?"],
    },
    kn: {
      explore: "ಈ ಮಹಡಿಯ ಎಲ್ಲ ಕೊಠಡಿ, ಲಿಫ್ಟ್ ಮತ್ತು ಶೌಚಾಲಯಗಳನ್ನು ನೋಡಿ",
      welcome: "ಎಂಟನೇ ಮಹಡಿಗೆ ಸ್ವಾಗತ.", often: "ಜನರು ಸಾಮಾನ್ಯವಾಗಿ ಕೇಳುವುದು",
      placeholder: "ನಿಮ್ಮ ಪ್ರಶ್ನೆ ಟೈಪ್ ಮಾಡಿ, ಅಥವಾ ಮೈಕ್ ಒತ್ತಿ", think: "ನೋಡುತ್ತೇನೆ", understood: "ನಾನು ಅರ್ಥಮಾಡಿಕೊಂಡದ್ದು:",
      human: "ರಿಸೆಪ್ಷನಿಸ್ಟ್ ಅವರನ್ನು ಕರೆಯಿರಿ", newvisitor: "ಮತ್ತೆ ಪ್ರಾರಂಭಿಸಿ", map: "ಮಹಡಿಯ ನಕ್ಷೆ", showWay: "ದಾರಿ ತೋರಿಸಿ",
      calling: "ರಿಸೆಪ್ಷನಿಸ್ಟ್ ಅವರನ್ನು ಕರೆಯುತ್ತಿದ್ದೇನೆ…", reception: "ರಿಸೆಪ್ಷನ್ ಡೆಸ್ಕ್", told: "ರಿಸೆಪ್ಷನಿಸ್ಟ್ ಅವರಿಗೆ ತಿಳಿಸಲಾಗಿದೆ, ಅವರು ಶೀಘ್ರದಲ್ಲೇ ನಿಮಗೆ ಸಹಾಯ ಮಾಡುತ್ತಾರೆ.",
      greeting: "ನಮಸ್ಕಾರ, ಸೆಂಟ್ರಲ್ ಬ್ಲಾಕ್‌ನ ಎಂಟನೇ ಮಹಡಿಗೆ ಸ್ವಾಗತ! ನಾನು ನಿಮ್ಮ ಎಐ ರಿಸೆಪ್ಷನಿಸ್ಟ್. ಯಾವ ಅಧ್ಯಾಪಕರು ಎಲ್ಲಿ ಕುಳಿತುಕೊಳ್ಳುತ್ತಾರೆ, ಅವರನ್ನು ಯಾವಾಗ ಭೇಟಿ ಮಾಡಬಹುದು, ಅಥವಾ ಕೊಠಡಿಯನ್ನು ಹೇಗೆ ಹುಡುಕುವುದು ಎಂದು ಹೇಳಬಲ್ಲೆ. ಮೈಕ್ ಒತ್ತಿ ನನ್ನನ್ನು ಕೇಳಿ.",
      chips: ["ಡಾ. ನಿಶಾ ವರ್ಗೀಸ್ ಅವರ ಕ್ಯಾಬಿನ್ ಎಲ್ಲಿದೆ?", "ಡಾ. ದೀಪಾ ವಿ ಜೋಸ್ ಶುಕ್ರವಾರ ಲಭ್ಯರಿದ್ದಾರೆಯೇ?", "ಕೊಠಡಿ 877 ಎಲ್ಲಿದೆ?", "ಡಿಎಸ್ಎ ಯಾರು ಕಲಿಸುತ್ತಾರೆ?"],
    },
    ml: {
      explore: "ഈ നിലയിലെ എല്ലാ മുറികളും ലിഫ്റ്റും ശുചിമുറികളും കാണുക",
      welcome: "എട്ടാം നിലയിലേക്ക് സ്വാഗതം.", often: "ആളുകൾ പലപ്പോഴും ചോദിക്കുന്നത്",
      placeholder: "ചോദ്യം ടൈപ്പ് ചെയ്യുക, അല്ലെങ്കിൽ മൈക്ക് അമർത്തുക", think: "ഞാൻ നോക്കട്ടെ", understood: "എനിക്ക് മനസ്സിലായത്:",
      human: "റിസപ്ഷനിസ്റ്റിനെ വിളിക്കുക", newvisitor: "വീണ്ടും തുടങ്ങുക", map: "നിലയുടെ ഭൂപടം", showWay: "വഴി കാണിക്കൂ",
      calling: "റിസപ്ഷനിസ്റ്റിനെ വിളിക്കുന്നു…", reception: "റിസപ്ഷൻ ഡെസ്ക്", told: "റിസപ്ഷനിസ്റ്റിനെ അറിയിച്ചിട്ടുണ്ട്, അവർ ഉടൻ നിങ്ങളെ സഹായിക്കും.",
      greeting: "നമസ്കാരം, സെൻട്രൽ ബ്ലോക്കിന്റെ എട്ടാം നിലയിലേക്ക് സ്വാഗതം! ഞാൻ നിങ്ങളുടെ എഐ റിസപ്ഷനിസ്റ്റാണ്. ഏത് അധ്യാപകൻ എവിടെയാണ് ഇരിക്കുന്നത്, അവരെ എപ്പോൾ കാണാം, ഒരു മുറി എങ്ങനെ കണ്ടെത്താം എന്നെല്ലാം ഞാൻ പറഞ്ഞുതരാം. മൈക്ക് അമർത്തി എന്നോട് ചോദിക്കൂ.",
      chips: ["ഡോ. നിഷ വർഗീസിന്റെ ക്യാബിൻ എവിടെയാണ്?", "ഡോ. ദീപ വി ജോസ് വെള്ളിയാഴ്ച ഒഴിവാണോ?", "മുറി 877 എവിടെയാണ്?", "ഡിഎസ്എ ആരാണ് പഠിപ്പിക്കുന്നത്?"],
    },
    te: {
      explore: "ఈ అంతస్తులోని అన్ని గదులు, లిఫ్ట్‌లు, మరుగుదొడ్లను చూడండి",
      welcome: "ఎనిమిదవ అంతస్తుకు స్వాగతం.", often: "ప్రజలు తరచుగా అడిగేవి",
      placeholder: "మీ ప్రశ్న టైప్ చేయండి, లేదా మైక్ నొక్కండి", think: "చూస్తాను", understood: "నాకు అర్థమైనది:",
      human: "రిసెప్షనిస్ట్‌ని పిలవండి", newvisitor: "మళ్ళీ మొదలుపెట్టండి", map: "అంతస్తు పటం", showWay: "దారి చూపండి",
      calling: "రిసెప్షనిస్ట్‌ని పిలుస్తున్నాను…", reception: "రిసెప్షన్ డెస్క్", told: "రిసెప్షనిస్ట్‌కు తెలియజేశాం, వారు త్వరలో మీకు సహాయం చేస్తారు.",
      greeting: "నమస్కారం, సెంట్రల్ బ్లాక్ ఎనిమిదవ అంతస్తుకు స్వాగతం! నేను మీ ఏఐ రిసెప్షనిస్ట్‌ని. అధ్యాపకులు ఎక్కడ కూర్చుంటారో, వారిని ఎప్పుడు కలవవచ్చో, ఒక గదిని ఎలా కనుగొనాలో నేను చెప్పగలను. మైక్ నొక్కి నన్ను అడగండి.",
      chips: ["డాక్టర్ నిషా వర్గీస్ క్యాబిన్ ఎక్కడ ఉంది?", "డాక్టర్ దీపా వి జోస్ శుక్రవారం ఖాళీగా ఉన్నారా?", "గది 877 ఎక్కడ ఉంది?", "డిఎస్ఎ ఎవరు బోధిస్తారు?"],
    },
    ta: {
      explore: "இந்த மாடியின் அனைத்து அறைகள், மின்தூக்கிகள், கழிப்பறைகளைப் பாருங்கள்",
      welcome: "எட்டாவது மாடிக்கு வரவேற்கிறோம்.", often: "மக்கள் அடிக்கடி கேட்பது",
      placeholder: "உங்கள் கேள்வியை தட்டச்சு செய்யுங்கள், அல்லது மைக்கை அழுத்துங்கள்", think: "பார்க்கிறேன்", understood: "எனக்குப் புரிந்தது:",
      human: "வரவேற்பாளரை அழையுங்கள்", newvisitor: "மீண்டும் தொடங்கு", map: "மாடி வரைபடம்", showWay: "வழி காட்டுங்கள்",
      calling: "வரவேற்பாளரை அழைக்கிறேன்…", reception: "வரவேற்பு மேசை", told: "வரவேற்பாளருக்குத் தெரிவிக்கப்பட்டது, அவர்கள் விரைவில் உங்களுக்கு உதவுவார்கள்.",
      greeting: "வணக்கம், சென்ட்ரல் பிளாக்கின் எட்டாவது மாடிக்கு வரவேற்கிறோம்! நான் உங்கள் ஏஐ வரவேற்பாளர். ஆசிரியர்கள் எங்கே அமர்ந்திருக்கிறார்கள், அவர்களை எப்போது சந்திக்கலாம், ஒரு அறையை எப்படிக் கண்டுபிடிப்பது என்பதை நான் சொல்ல முடியும். மைக்கை அழுத்தி என்னிடம் கேளுங்கள்.",
      chips: ["டாக்டர் நிஷா வர்கீஸ் கேபின் எங்கே இருக்கிறது?", "டாக்டர் தீபா வி ஜோஸ் வெள்ளிக்கிழமை இருக்கிறாரா?", "அறை 877 எங்கே இருக்கிறது?", "டிஎஸ்ஏ யார் கற்பிக்கிறார்கள்?"],
    },
  };
  const NATIVE = { en: "English", hi: "हिन्दी", kn: "ಕನ್ನಡ", ml: "മലയാളം", te: "తెలుగు", ta: "தமிழ்" };
  const BCP47 = { en: "en-IN", hi: "hi-IN", kn: "kn-IN", ml: "ml-IN", te: "te-IN", ta: "ta-IN" };
  let current = "en", enabled = false, away = null, awayTimer = 0;

  const code = () => (UI[current] ? current : "en");
  const t = (key) => (UI[code()][key] ?? UI.en[key]);

  // The page's fixed words, in the current language.
  function apply() {
    const set = (sel, text) => { const el = document.querySelector(sel); if (el) el.textContent = text; };
    set("#human span", t("human"));
    set("#newvisitor span", t("newvisitor"));
    set("#map-toggle span", t("map"));
    set("#intro-title", t("welcome"));
    set("#explore-open", t("explore"));
    set(".starters-label", t("often"));
    document.documentElement.lang = BCP47[code()];
    document.querySelectorAll(".chip").forEach((chip, i) => { if (t("chips")[i]) chip.textContent = t("chips")[i]; });
    const q = document.getElementById("question");
    if (q && !document.body.classList.contains("listening")) q.placeholder = t("placeholder");
    document.querySelectorAll(".lang-btn").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.lang === code())));
  }

  function set(next, { fromVisitor = false } = {}) {
    if (!UI[next] || next === current) return;
    current = next;
    apply();
    loadReception();
    window.dispatchEvent(new CustomEvent("languagechange-kiosk", { detail: { lang: next, fromVisitor } }));
  }

  // What the visitor typed or said decides the language; the screen follows ("automatic").
  function adopt(lang) { if (lang && lang !== current && UI[lang]) set(lang); }

  async function init(setLanguage) {
    let info = null;
    try { info = await (await fetch("/api/languages")).json(); } catch { /* English only */ }
    enabled = !!info?.enabled;
    const bar = document.getElementById("lang-bar");
    if (!bar) return;
    bar.replaceChildren();
    bar.hidden = !enabled;
    if (!enabled) return;
    for (const l of info.languages) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "lang-btn";
      b.dataset.lang = l.code;
      b.textContent = NATIVE[l.code] || l.native;
      b.lang = BCP47[l.code];
      b.addEventListener("click", () => { set(l.code, { fromVisitor: true }); setLanguage?.(l.code); });
      bar.append(b);
    }
    apply();
    loadReception();
    clearInterval(awayTimer);
    awayTimer = setInterval(loadReception, 30000);  // the office may change it any time
  }

  // The notice while the receptionist is away, in the visitor's language, with who to meet and the way there.
  async function loadReception() {
    const bar = document.getElementById("reception-bar");
    if (!bar) return;
    let r = null;
    try { r = await (await fetch(`/api/reception?lang=${code()}`)).json(); } catch { /* keep what is shown */ return; }
    away = r?.away ? r : null;
    bar.hidden = !away;
    if (!away) return;
    document.getElementById("reception-label").textContent = t("reception");
    document.getElementById("reception-text").textContent = away.text || "";
    const go = document.getElementById("reception-go");
    go.hidden = !away.coordinator?.route_to;
    go.textContent = t("showWay");
    go.onclick = async () => {
      try {
        const route = await (await fetch(`/api/route/${encodeURIComponent(away.coordinator.route_to)}`)).json();
        window.showRouteFor?.(route);
      } catch { /* the notice already says where */ }
    };
  }

  return {
    t, apply, set, adopt, init, loadReception,
    get current() { return current; }, get enabled() { return enabled; }, get away() { return away; },
    bcp47: () => BCP47[code()], ui: UI,
  };
})();

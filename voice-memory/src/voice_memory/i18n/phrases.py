"""Hand-written phrases for the messages that matter most, in every language.

Machine translation is good, but these are the sentences a visitor depends on: calling the receptionist, being told the
receptionist is away and who to meet instead, "I didn't understand". They are written out, so they are always correct,
instant, and the same every time. Everything else is translated by the model (``interpreter.py``) and checked.

**These were written by an AI assistant, not by native speakers. Have a native speaker of each language read
this file once** (``python -m voice_memory.i18n.phrases`` prints them all). Fix a phrase here and it is used at once.

A phrase may have ``{slots}``. ``match`` recognises an English sentence built from a phrase (also with its slots filled
in), so messages written elsewhere in English ("Would you like me to call the receptionist for you?") are swapped for the
curated version automatically.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# key -> {lang: text}. The "en" text must equal the English text used by the rest of the system (settings.yaml).
PHRASES: dict[str, dict[str, str]] = {
    "offer_receptionist": {
        "en": "Would you like me to call the receptionist for you?",
        "hi": "क्या आप चाहेंगे कि मैं आपके लिए रिसेप्शनिस्ट को बुला दूँ?",
        "kn": "ನಿಮಗಾಗಿ ರಿಸೆಪ್ಷನಿಸ್ಟ್ ಅವರನ್ನು ಕರೆಯಬೇಕೇ?",
        "ml": "ഞാൻ നിങ്ങൾക്കായി റിസപ്ഷനിസ്റ്റിനെ വിളിക്കട്ടെ?",
        "te": "నేను మీ కోసం రిసెప్షనిస్ట్‌ని పిలవమంటారా?",
        "ta": "உங்களுக்காக வரவேற்பாளரை அழைக்கட்டுமா?",
    },
    "handoff_confirmed": {
        "en": "I've let the receptionist know. Please wait here, or walk over to the front desk, and they will help you.",
        "hi": "मैंने रिसेप्शनिस्ट को सूचित कर दिया है। कृपया यहीं प्रतीक्षा करें, या फ्रंट डेस्क पर चले जाएँ, वे आपकी सहायता करेंगे।",
        "kn": "ನಾನು ರಿಸೆಪ್ಷನಿಸ್ಟ್ ಅವರಿಗೆ ತಿಳಿಸಿದ್ದೇನೆ. ದಯವಿಟ್ಟು ಇಲ್ಲಿಯೇ ಕಾಯಿರಿ, ಅಥವಾ ಮುಂಭಾಗದ ಡೆಸ್ಕ್‌ಗೆ ಹೋಗಿ, ಅವರು ನಿಮಗೆ ಸಹಾಯ ಮಾಡುತ್ತಾರೆ.",
        "ml": "ഞാൻ റിസപ്ഷനിസ്റ്റിനെ അറിയിച്ചിട്ടുണ്ട്. ദയവായി ഇവിടെ കാത്തിരിക്കുക, അല്ലെങ്കിൽ ഫ്രണ്ട് ഡെസ്കിലേക്ക് പോകുക; അവർ നിങ്ങളെ സഹായിക്കും.",
        "te": "నేను రిసెప్షనిస్ట్‌కు తెలియజేశాను. దయచేసి ఇక్కడే వేచి ఉండండి, లేదా ఫ్రంట్ డెస్క్ వద్దకు వెళ్లండి, వారు మీకు సహాయం చేస్తారు.",
        "ta": "நான் வரவேற்பாளருக்குத் தெரிவித்துவிட்டேன். தயவுசெய்து இங்கேயே காத்திருங்கள், அல்லது முன் மேசைக்குச் செல்லுங்கள்; அவர்கள் உங்களுக்கு உதவுவார்கள்.",
    },
    "handoff_declined": {
        "en": "No problem. You can ask me something else.",
        "hi": "कोई बात नहीं। आप मुझसे कुछ और पूछ सकते हैं।",
        "kn": "ಪರವಾಗಿಲ್ಲ. ನೀವು ನನ್ನನ್ನು ಬೇರೇನಾದರೂ ಕೇಳಬಹುದು.",
        "ml": "കുഴപ്പമില്ല. നിങ്ങൾക്ക് എന്നോട് മറ്റെന്തെങ്കിലും ചോദിക്കാം.",
        "te": "పర్వాలేదు. మీరు నన్ను ఇంకేదైనా అడగవచ్చు.",
        "ta": "பரவாயில்லை. நீங்கள் என்னிடம் வேறு ஏதாவது கேட்கலாம்.",
    },
    "rag_unavailable": {
        "en": "I'm sorry, I'm having trouble looking that up right now. Please check with the receptionist at the desk.",
        "hi": "क्षमा करें, अभी मुझे यह जानकारी देखने में परेशानी हो रही है। कृपया डेस्क पर रिसेप्शनिस्ट से पूछ लें।",
        "kn": "ಕ್ಷಮಿಸಿ, ಈಗ ಆ ಮಾಹಿತಿಯನ್ನು ಹುಡುಕಲು ನನಗೆ ತೊಂದರೆಯಾಗುತ್ತಿದೆ. ದಯವಿಟ್ಟು ಡೆಸ್ಕ್‌ನಲ್ಲಿರುವ ರಿಸೆಪ್ಷನಿಸ್ಟ್ ಅವರನ್ನು ಕೇಳಿ.",
        "ml": "ക്ഷമിക്കണം, ഇപ്പോൾ ഇത് പരിശോധിക്കാൻ എനിക്ക് ബുദ്ധിമുട്ടുണ്ട്. ദയവായി ഡെസ്കിലെ റിസപ്ഷനിസ്റ്റിനോട് ചോദിക്കുക.",
        "te": "క్షమించండి, ఇప్పుడు ఆ సమాచారాన్ని చూడడంలో నాకు ఇబ్బంది ఉంది. దయచేసి డెస్క్ వద్ద ఉన్న రిసెప్షనిస్ట్‌ను అడగండి.",
        "ta": "மன்னிக்கவும், இப்போது அதைத் தேடுவதில் எனக்குச் சிக்கல் உள்ளது. தயவுசெய்து மேசையில் உள்ள வரவேற்பாளரிடம் கேளுங்கள்.",
    },
    "no_speech": {
        "en": "Sorry, I didn't catch that. Could you say it again?",
        "hi": "क्षमा करें, मैं सुन नहीं पाई। क्या आप दोबारा बोल सकते हैं?",
        "kn": "ಕ್ಷಮಿಸಿ, ನನಗೆ ಕೇಳಿಸಲಿಲ್ಲ. ದಯವಿಟ್ಟು ಇನ್ನೊಮ್ಮೆ ಹೇಳುವಿರಾ?",
        "ml": "ക്ഷമിക്കണം, എനിക്ക് കേൾക്കാൻ കഴിഞ്ഞില്ല. ദയവായി ഒന്നുകൂടി പറയാമോ?",
        "te": "క్షమించండి, నాకు వినిపించలేదు. దయచేసి మళ్ళీ చెప్పగలరా?",
        "ta": "மன்னிக்கவும், எனக்குக் கேட்கவில்லை. தயவுசெய்து மீண்டும் சொல்ல முடியுமா?",
    },
    "unsupported_language": {
        "en": "I can help in English, Hindi, Kannada, Malayalam, Telugu and Tamil. Please ask in one of these languages.",
        "hi": "मैं अंग्रेज़ी, हिन्दी, कन्नड़, मलयालम, तेलुगु और तमिल में मदद कर सकती हूँ। कृपया इनमें से किसी भाषा में पूछें।",
        "kn": "ನಾನು ಇಂಗ್ಲಿಷ್, ಹಿಂದಿ, ಕನ್ನಡ, ಮಲಯಾಳಂ, ತೆಲುಗು ಮತ್ತು ತಮಿಳಿನಲ್ಲಿ ಸಹಾಯ ಮಾಡಬಲ್ಲೆ. ದಯವಿಟ್ಟು ಈ ಭಾಷೆಗಳಲ್ಲಿ ಒಂದರಲ್ಲಿ ಕೇಳಿ.",
        "ml": "എനിക്ക് ഇംഗ്ലീഷ്, ഹിന്ദി, കന്നഡ, മലയാളം, തെലുങ്ക്, തമിഴ് ഭാഷകളിൽ സഹായിക്കാൻ കഴിയും. ദയവായി ഇവയിലൊന്നിൽ ചോദിക്കുക.",
        "te": "నేను ఇంగ్లీష్, హిందీ, కన్నడ, మలయాళం, తెలుగు మరియు తమిళంలో సహాయం చేయగలను. దయచేసి వీటిలో ఏదైనా ఒక భాషలో అడగండి.",
        "ta": "நான் ஆங்கிலம், இந்தி, கன்னடம், மலையாளம், தெலுங்கு மற்றும் தமிழில் உதவ முடியும். தயவுசெய்து இவற்றில் ஏதாவது ஒரு மொழியில் கேளுங்கள்.",
    },
    "cannot_translate": {
        "en": "I'm sorry, I couldn't understand that. Please try again, or ask the receptionist at the desk.",
        "hi": "क्षमा करें, मैं यह समझ नहीं पाई। कृपया दोबारा प्रयास करें, या डेस्क पर रिसेप्शनिस्ट से पूछें।",
        "kn": "ಕ್ಷಮಿಸಿ, ನನಗೆ ಅರ್ಥವಾಗಲಿಲ್ಲ. ದಯವಿಟ್ಟು ಮತ್ತೊಮ್ಮೆ ಪ್ರಯತ್ನಿಸಿ, ಅಥವಾ ಡೆಸ್ಕ್‌ನಲ್ಲಿರುವ ರಿಸೆಪ್ಷನಿಸ್ಟ್ ಅವರನ್ನು ಕೇಳಿ.",
        "ml": "ക്ഷമിക്കണം, എനിക്ക് അത് മനസ്സിലായില്ല. ദയവായി വീണ്ടും ശ്രമിക്കുക, അല്ലെങ്കിൽ ഡെസ്കിലെ റിസപ്ഷനിസ്റ്റിനോട് ചോദിക്കുക.",
        "te": "క్షమించండి, నాకు అర్థం కాలేదు. దయచేసి మళ్ళీ ప్రయత్నించండి, లేదా డెస్క్ వద్ద ఉన్న రిసెప్షనిస్ట్‌ను అడగండి.",
        "ta": "மன்னிக்கவும், எனக்குப் புரியவில்லை. தயவுசெய்து மீண்டும் முயற்சிக்கவும், அல்லது மேசையில் உள்ள வரவேற்பாளரிடம் கேளுங்கள்.",
    },
    # ---- the answers that carry most of the traffic ----
    "email_is": {
        "en": "{name}'s email is {email}.",
        "hi": "{name} का ईमेल {email} है।",
        "kn": "{name} ಅವರ ಇಮೇಲ್ ವಿಳಾಸ {email}.",
        "ml": "{name}-ന്റെ ഇമെയിൽ വിലാസം {email} ആണ്.",
        "te": "{name} గారి ఇమెయిల్ చిరునామా {email}.",
        "ta": "{name} அவர்களின் மின்னஞ்சல் முகவரி {email}.",
    },
    "office_room": {
        "en": "{name}'s office is room {room}, Central Block, Eighth Floor, here on this floor.",
        "hi": "{name} का कार्यालय कमरा {room} में है, सेंट्रल ब्लॉक, आठवीं मंज़िल, यहीं इसी मंज़िल पर।",
        "kn": "{name} ಅವರ ಕಚೇರಿ ಕೊಠಡಿ ಸಂಖ್ಯೆ {room}ರಲ್ಲಿದೆ, ಸೆಂಟ್ರಲ್ ಬ್ಲಾಕ್, ಎಂಟನೇ ಮಹಡಿ, ಇದೇ ಮಹಡಿಯಲ್ಲಿ.",
        "ml": "{name}-ന്റെ ഓഫീസ് സെൻട്രൽ ബ്ലോക്ക്, എട്ടാം നിലയിൽ, ഈ നിലയിൽ തന്നെ, മുറി {room}-ൽ ആണ്.",
        "te": "{name} గారి కార్యాలయం సెంట్రల్ బ్లాక్, ఎనిమిదవ అంతస్తులో, ఇదే అంతస్తులో, గది {room} లో ఉంది.",
        "ta": "{name} அவர்களின் அலுவலகம் சென்ட்ரல் பிளாக், எட்டாவது மாடியில், இதே மாடியில், அறை {room} இல் உள்ளது.",
    },
    "cannot_verify": {
        "en": "I'm sorry, I can't verify that. Please check with the receptionist at the desk.",
        "hi": "क्षमा करें, मैं इसकी पुष्टि नहीं कर सकती। कृपया डेस्क पर रिसेप्शनिस्ट से पूछें।",
        "kn": "ಕ್ಷಮಿಸಿ, ಇದನ್ನು ನನಗೆ ಖಚಿತಪಡಿಸಲು ಸಾಧ್ಯವಿಲ್ಲ. ದಯವಿಟ್ಟು ಡೆಸ್ಕ್‌ನಲ್ಲಿರುವ ರಿಸೆಪ್ಷನಿಸ್ಟ್ ಅವರನ್ನು ಕೇಳಿ.",
        "ml": "ക്ഷമിക്കണം, എനിക്ക് ഇത് സ്ഥിരീകരിക്കാൻ കഴിയില്ല. ദയവായി ഡെസ്കിലെ റിസപ്ഷനിസ്റ്റിനോട് ചോദിക്കുക.",
        "te": "క్షమించండి, నేను దీనిని ధృవీకరించలేను. దయచేసి డెస్క్ వద్ద ఉన్న రిసెప్షనిస్ట్‌ను అడగండి.",
        "ta": "மன்னிக்கவும், இதை என்னால் உறுதிப்படுத்த முடியவில்லை. தயவுசெய்து மேசையில் உள்ள வரவேற்பாளரிடம் கேளுங்கள்.",
    },
    "out_of_scope_1": {
        "en": "I'm sorry, I can only help with faculty, rooms, timetables and consultation hours on this floor.",
        "hi": "क्षमा करें, मैं इस मंज़िल पर केवल फैकल्टी, कमरों, समय-सारणी और परामर्श समय में ही मदद कर सकती हूँ।",
        "kn": "ಕ್ಷಮಿಸಿ, ಈ ಮಹಡಿಯಲ್ಲಿರುವ ಅಧ್ಯಾಪಕರು, ಕೊಠಡಿಗಳು, ವೇಳಾಪಟ್ಟಿಗಳು ಮತ್ತು ಸಮಾಲೋಚನಾ ಸಮಯದ ಬಗ್ಗೆ ಮಾತ್ರ ನಾನು ಸಹಾಯ ಮಾಡಬಲ್ಲೆ.",
        "ml": "ക്ഷമിക്കണം, ഈ നിലയിലെ അധ്യാപകർ, മുറികൾ, ടൈംടേബിളുകൾ, കൺസൾട്ടേഷൻ സമയം എന്നിവയിൽ മാത്രമേ എനിക്ക് സഹായിക്കാൻ കഴിയൂ.",
        "te": "క్షమించండి, ఈ అంతస్తులోని అధ్యాపకులు, గదులు, టైమ్‌టేబుళ్లు మరియు సంప్రదింపు సమయాల గురించి మాత్రమే నేను సహాయం చేయగలను.",
        "ta": "மன்னிக்கவும், இந்த மாடியில் உள்ள ஆசிரியர்கள், அறைகள், கால அட்டவணைகள் மற்றும் ஆலோசனை நேரங்கள் குறித்து மட்டுமே என்னால் உதவ முடியும்.",
    },
    "out_of_scope_2": {
        "en": "For anything else, please ask the receptionist at the desk.",
        "hi": "किसी और जानकारी के लिए कृपया डेस्क पर रिसेप्शनिस्ट से पूछें।",
        "kn": "ಬೇರೆ ಯಾವುದಕ್ಕೂ ದಯವಿಟ್ಟು ಡೆಸ್ಕ್‌ನಲ್ಲಿರುವ ರಿಸೆಪ್ಷನಿಸ್ಟ್ ಅವರನ್ನು ಕೇಳಿ.",
        "ml": "മറ്റെന്തിനും ദയവായി ഡെസ്കിലെ റിസപ്ഷനിസ്റ്റിനോട് ചോദിക്കുക.",
        "te": "మరేదైనా విషయానికి దయచేసి డెస్క్ వద్ద ఉన్న రిసెప్షనిస్ట్‌ను అడగండి.",
        "ta": "வேறு எதற்கும் தயவுசெய்து மேசையில் உள்ள வரவேற்பாளரிடம் கேளுங்கள்.",
    },
    "greet_1": {
        "en": "Hello, and welcome to the Computer Science department on the 8th floor of Central Block.",
        "hi": "नमस्ते, सेंट्रल ब्लॉक की 8वीं मंज़िल पर कंप्यूटर साइंस विभाग में आपका स्वागत है।",
        "kn": "ನಮಸ್ಕಾರ, ಸೆಂಟ್ರಲ್ ಬ್ಲಾಕ್‌ನ 8ನೇ ಮಹಡಿಯಲ್ಲಿರುವ ಕಂಪ್ಯೂಟರ್ ಸೈನ್ಸ್ ವಿಭಾಗಕ್ಕೆ ಸ್ವಾಗತ.",
        "ml": "നമസ്കാരം, സെൻട്രൽ ബ്ലോക്കിന്റെ എട്ടാം നിലയിലെ കമ്പ്യൂട്ടർ സയൻസ് വിഭാഗത്തിലേക്ക് സ്വാഗതം.",
        "te": "నమస్కారం, సెంట్రల్ బ్లాక్ 8వ అంతస్తులోని కంప్యూటర్ సైన్స్ విభాగానికి స్వాగతం.",
        "ta": "வணக்கம், சென்ட்ரல் பிளாக்கின் 8வது மாடியில் உள்ள கணினி அறிவியல் துறைக்கு வரவேற்கிறோம்.",
    },
    "greet_2": {
        "en": "How can I help you today?",
        "hi": "आज मैं आपकी क्या मदद कर सकती हूँ?",
        "kn": "ಇಂದು ನಾನು ನಿಮಗೆ ಹೇಗೆ ಸಹಾಯ ಮಾಡಲಿ?",
        "ml": "ഇന്ന് ഞാൻ നിങ്ങളെ എങ്ങനെ സഹായിക്കണം?",
        "te": "ఈరోజు నేను మీకు ఎలా సహాయం చేయగలను?",
        "ta": "இன்று நான் உங்களுக்கு எப்படி உதவ வேண்டும்?",
    },
    "youre_welcome": {
        "en": "You're welcome. Have a good day!",
        "hi": "कोई बात नहीं। आपका दिन शुभ हो!",
        "kn": "ಪರವಾಗಿಲ್ಲ. ನಿಮ್ಮ ದಿನ ಶುಭವಾಗಿರಲಿ!",
        "ml": "ഒരു കുഴപ്പവുമില്ല. നിങ്ങൾക്ക് ശുഭദിനം!",
        "te": "పర్వాలేదు. మీ రోజు శుభంగా గడవాలి!",
        "ta": "பரவாயில்லை. இனிய நாளாக அமையட்டும்!",
    },
    "about_me_1": {
        "en": "I'm the virtual receptionist for this floor.",
        "hi": "मैं इस मंज़िल की वर्चुअल रिसेप्शनिस्ट हूँ।",
        "kn": "ನಾನು ಈ ಮಹಡಿಯ ವರ್ಚುವಲ್ ರಿಸೆಪ್ಷನಿಸ್ಟ್.",
        "ml": "ഞാൻ ഈ നിലയിലെ വെർച്വൽ റിസപ്ഷനിസ്റ്റ് ആണ്.",
        "te": "నేను ఈ అంతస్తు వర్చువల్ రిసెప్షనిస్ట్‌ని.",
        "ta": "நான் இந்த மாடியின் மெய்நிகர் வரவேற்பாளர்.",
    },
    "about_me_2": {
        "en": "I can help you find faculty members, rooms, timetables and consultation hours.",
        "hi": "मैं आपको फैकल्टी, कमरे, समय-सारणी और परामर्श समय ढूँढने में मदद कर सकती हूँ।",
        "kn": "ಅಧ್ಯಾಪಕರು, ಕೊಠಡಿಗಳು, ವೇಳಾಪಟ್ಟಿಗಳು ಮತ್ತು ಸಮಾಲೋಚನಾ ಸಮಯವನ್ನು ಹುಡುಕಲು ನಾನು ನಿಮಗೆ ಸಹಾಯ ಮಾಡಬಲ್ಲೆ.",
        "ml": "അധ്യാപകർ, മുറികൾ, ടൈംടേബിളുകൾ, കൺസൾട്ടേഷൻ സമയം എന്നിവ കണ്ടെത്താൻ എനിക്ക് നിങ്ങളെ സഹായിക്കാൻ കഴിയും.",
        "te": "అధ్యాపకులు, గదులు, టైమ్‌టేబుళ్లు మరియు సంప్రదింపు సమయాలను కనుగొనడంలో నేను మీకు సహాయం చేయగలను.",
        "ta": "ஆசிரியர்கள், அறைகள், கால அட்டவணைகள் மற்றும் ஆலோசனை நேரங்களைக் கண்டறிய நான் உங்களுக்கு உதவ முடியும்.",
    },
    # ---- the receptionist is away ----
    "away_leave": {
        "en": "The receptionist is on leave.",
        "hi": "रिसेप्शनिस्ट अभी अवकाश पर हैं।",
        "kn": "ರಿಸೆಪ್ಷನಿಸ್ಟ್ ಅವರು ರಜೆಯಲ್ಲಿದ್ದಾರೆ.",
        "ml": "റിസപ്ഷനിസ്റ്റ് അവധിയിലാണ്.",
        "te": "రిసెప్షనిస్ట్ సెలవులో ఉన్నారు.",
        "ta": "வரவேற்பாளர் விடுப்பில் இருக்கிறார்.",
    },
    "away_unavailable": {
        "en": "The receptionist is not available right now.",
        "hi": "रिसेप्शनिस्ट अभी उपलब्ध नहीं हैं।",
        "kn": "ರಿಸೆಪ್ಷನಿಸ್ಟ್ ಅವರು ಈಗ ಲಭ್ಯವಿಲ್ಲ.",
        "ml": "റിസപ്ഷനിസ്റ്റ് ഇപ്പോൾ ലഭ്യമല്ല.",
        "te": "రిసెప్షనిస్ట్ ప్రస్తుతం అందుబాటులో లేరు.",
        "ta": "வரவேற்பாளர் இப்போது இல்லை.",
    },
    "away_back": {
        "en": "They will be back on {date}.",
        "hi": "वे {date} को वापस आएँगे।",
        "kn": "ಅವರು {date} ರಂದು ಹಿಂತಿರುಗುತ್ತಾರೆ.",
        "ml": "അവർ {date}-ന് തിരിച്ചെത്തും.",
        "te": "వారు {date} న తిరిగి వస్తారు.",
        "ta": "அவர் {date} அன்று திரும்பி வருவார்.",
    },
    "coord_meet_room": {
        "en": "You can meet {name}, the programme coordinator, in room {room}.",
        "hi": "आप कमरा {room} में प्रोग्राम कोऑर्डिनेटर {name} से मिल सकते हैं।",
        "kn": "ನೀವು ಕೊಠಡಿ ಸಂಖ್ಯೆ {room}ರಲ್ಲಿರುವ ಪ್ರೋಗ್ರಾಂ ಕೋಆರ್ಡಿನೇಟರ್ {name} ಅವರನ್ನು ಭೇಟಿ ಮಾಡಬಹುದು.",
        "ml": "നിങ്ങൾക്ക് മുറി നമ്പർ {room}-ൽ പ്രോഗ്രാം കോർഡിനേറ്ററായ {name}-നെ കാണാം.",
        "te": "మీరు గది {room} లో ఉన్న ప్రోగ్రామ్ కోఆర్డినేటర్ {name} గారిని కలవవచ్చు.",
        "ta": "நீங்கள் அறை {room} இல் உள்ள திட்ட ஒருங்கிணைப்பாளர் {name} அவர்களைச் சந்திக்கலாம்.",
    },
    "coord_meet": {
        "en": "You can meet {name}, the programme coordinator.",
        "hi": "आप प्रोग्राम कोऑर्डिनेटर {name} से मिल सकते हैं।",
        "kn": "ನೀವು ಪ್ರೋಗ್ರಾಂ ಕೋಆರ್ಡಿನೇಟರ್ {name} ಅವರನ್ನು ಭೇಟಿ ಮಾಡಬಹುದು.",
        "ml": "നിങ്ങൾക്ക് പ്രോഗ്രാം കോർഡിനേറ്ററായ {name}-നെ കാണാം.",
        "te": "మీరు ప్రోగ్రామ్ కోఆర్డినేటర్ {name} గారిని కలవవచ్చు.",
        "ta": "நீங்கள் திட்ட ஒருங்கிணைப்பாளர் {name} அவர்களைச் சந்திக்கலாம்.",
    },
    "coord_busy_class": {
        "en": "{name} is in a class until {time}.",
        "hi": "{name} {time} तक कक्षा में हैं।",
        "kn": "{name} ಅವರು {time} ರವರೆಗೆ ತರಗತಿಯಲ್ಲಿದ್ದಾರೆ.",
        "ml": "{name} {time} വരെ ക്ലാസിലാണ്.",
        "te": "{name} గారు {time} వరకు తరగతిలో ఉన్నారు.",
        "ta": "{name} அவர்கள் {time} வரை வகுப்பில் இருக்கிறார்கள்.",
    },
    "coord_busy_meeting": {
        "en": "{name} is in a meeting until {time}.",
        "hi": "{name} {time} तक मीटिंग में हैं।",
        "kn": "{name} ಅವರು {time} ರವರೆಗೆ ಸಭೆಯಲ್ಲಿದ್ದಾರೆ.",
        "ml": "{name} {time} വരെ മീറ്റിംഗിലാണ്.",
        "te": "{name} గారు {time} వరకు సమావేశంలో ఉన్నారు.",
        "ta": "{name} அவர்கள் {time} வரை கூட்டத்தில் இருக்கிறார்கள்.",
    },
    "coord_busy_out": {
        "en": "{name} is out of the office until {time}.",
        "hi": "{name} {time} तक कार्यालय से बाहर हैं।",
        "kn": "{name} ಅವರು {time} ರವರೆಗೆ ಕಚೇರಿಯಿಂದ ಹೊರಗಿದ್ದಾರೆ.",
        "ml": "{name} {time} വരെ ഓഫീസിന് പുറത്താണ്.",
        "te": "{name} గారు {time} వరకు కార్యాలయంలో లేరు.",
        "ta": "{name} அவர்கள் {time} வரை அலுவலகத்தில் இல்லை.",
    },
    "coord_busy_leave": {
        "en": "{name} is on leave today.",
        "hi": "{name} आज अवकाश पर हैं।",
        "kn": "{name} ಅವರು ಇಂದು ರಜೆಯಲ್ಲಿದ್ದಾರೆ.",
        "ml": "{name} ഇന്ന് അവധിയിലാണ്.",
        "te": "{name} గారు ఈరోజు సెలవులో ఉన్నారు.",
        "ta": "{name} அவர்கள் இன்று விடுப்பில் இருக்கிறார்கள்.",
    },
    "coord_wait": {
        "en": "Please wait a little, or come back after that.",
        "hi": "कृपया थोड़ी देर प्रतीक्षा करें, या उसके बाद आएँ।",
        "kn": "ದಯವಿಟ್ಟು ಸ್ವಲ್ಪ ಕಾಯಿರಿ, ಅಥವಾ ಅದರ ನಂತರ ಬನ್ನಿ.",
        "ml": "ദയവായി അൽപ്പം കാത്തിരിക്കുക, അല്ലെങ്കിൽ അതിനുശേഷം വരൂ.",
        "te": "దయచేసి కొంచెం వేచి ఉండండి, లేదా ఆ తర్వాత రండి.",
        "ta": "தயவுசெய்து சிறிது நேரம் காத்திருங்கள், அல்லது அதற்குப் பிறகு வாருங்கள்.",
    },
    "shown_way": {
        "en": "I've shown you the way on the map.",
        "hi": "मैंने आपको नक्शे पर रास्ता दिखा दिया है।",
        "kn": "ನಕ್ಷೆಯಲ್ಲಿ ದಾರಿಯನ್ನು ತೋರಿಸಿದ್ದೇನೆ.",
        "ml": "ഭൂപടത്തിൽ വഴി കാണിച്ചിട്ടുണ്ട്.",
        "te": "మ్యాప్‌లో దారి చూపించాను.",
        "ta": "வரைபடத்தில் வழியைக் காட்டியுள்ளேன்.",
    },
    "no_coordinator": {
        "en": "Please wait here, or ask at the front desk.",
        "hi": "कृपया यहीं प्रतीक्षा करें, या फ्रंट डेस्क पर पूछें।",
        "kn": "ದಯವಿಟ್ಟು ಇಲ್ಲಿಯೇ ಕಾಯಿರಿ, ಅಥವಾ ಮುಂಭಾಗದ ಡೆಸ್ಕ್‌ನಲ್ಲಿ ಕೇಳಿ.",
        "ml": "ദയവായി ഇവിടെ കാത്തിരിക്കുക, അല്ലെങ്കിൽ ഫ്രണ്ട് ഡെസ്കിൽ ചോദിക്കുക.",
        "te": "దయచేసి ఇక్కడే వేచి ఉండండి, లేదా ఫ్రంట్ డెస్క్ వద్ద అడగండి.",
        "ta": "தயவுசெய்து இங்கேயே காத்திருங்கள், அல்லது முன் மேசையில் கேளுங்கள்.",
    },
    "offer_coordinator": {
        "en": "Would you like me to tell {name} that you are coming?",
        "hi": "क्या आप चाहेंगे कि मैं {name} को बता दूँ कि आप आ रहे हैं?",
        "kn": "ನೀವು ಬರುತ್ತಿರುವುದಾಗಿ {name} ಅವರಿಗೆ ತಿಳಿಸಬೇಕೇ?",
        "ml": "നിങ്ങൾ വരുന്ന കാര്യം {name}-നെ ഞാൻ അറിയിക്കട്ടെ?",
        "te": "మీరు వస్తున్నారని {name} గారికి తెలియజేయమంటారా?",
        "ta": "நீங்கள் வருவதை {name} அவர்களுக்குத் தெரிவிக்கட்டுமா?",
    },
    # ---- buttons ----
    "opt_coordinator": {
        "en": "Talk to the programme coordinator",
        "hi": "प्रोग्राम कोऑर्डिनेटर से बात करें",
        "kn": "ಪ್ರೋಗ್ರಾಂ ಕೋಆರ್ಡಿನೇಟರ್ ಜೊತೆ ಮಾತನಾಡಿ",
        "ml": "പ്രോഗ്രാം കോർഡിനേറ്ററോട് സംസാരിക്കുക",
        "te": "ప్రోగ్రామ్ కోఆర్డినేటర్‌తో మాట్లాడండి",
        "ta": "திட்ட ஒருங்கிணைப்பாளருடன் பேசுங்கள்",
    },
    "opt_receptionist": {
        "en": "Talk to the receptionist",
        "hi": "रिसेप्शनिस्ट से बात करें",
        "kn": "ರಿಸೆಪ್ಷನಿಸ್ಟ್ ಜೊತೆ ಮಾತನಾಡಿ",
        "ml": "റിസപ്ഷനിസ്റ്റിനോട് സംസാരിക്കുക",
        "te": "రిసెప్షనిస్ట్‌తో మాట్లాడండి",
        "ta": "வரவேற்பாளருடன் பேசுங்கள்",
    },
    "opt_ask_again": {
        "en": "Ask another question",
        "hi": "दूसरा प्रश्न पूछें",
        "kn": "ಇನ್ನೊಂದು ಪ್ರಶ್ನೆ ಕೇಳಿ",
        "ml": "മറ്റൊരു ചോദ്യം ചോദിക്കുക",
        "te": "మరొక ప్రశ్న అడగండి",
        "ta": "இன்னொரு கேள்வி கேளுங்கள்",
    },
    "opt_send": {
        "en": "Yes, send it",
        "hi": "हाँ, भेज दें",
        "kn": "ಹೌದು, ಕಳುಹಿಸಿ",
        "ml": "അതെ, അയയ്ക്കുക",
        "te": "అవును, పంపండి",
        "ta": "ஆம், அனுப்புங்கள்",
    },
    "opt_cancel": {
        "en": "No, cancel",
        "hi": "नहीं, रद्द करें",
        "kn": "ಇಲ್ಲ, ರದ್ದುಮಾಡಿ",
        "ml": "വേണ്ട, റദ്ദാക്കുക",
        "te": "వద్దు, రద్దు చేయండి",
        "ta": "இல்லை, ரத்து செய்யுங்கள்",
    },
    "opt_skip": {
        "en": "Skip",
        "hi": "छोड़ें",
        "kn": "ಬಿಟ್ಟುಬಿಡಿ",
        "ml": "ഒഴിവാക്കുക",
        "te": "దాటవేయండి",
        "ta": "தவிர்க்கவும்",
    },
    "opt_yes": {"en": "Yes", "hi": "हाँ", "kn": "ಹೌದು", "ml": "അതെ", "te": "అవును", "ta": "ஆம்"},
    "opt_no": {"en": "No", "hi": "नहीं", "kn": "ಇಲ್ಲ", "ml": "ഇല്ല", "te": "లేదు", "ta": "இல்லை"},
}

_SLOT = re.compile(r"\{(\w+)\}")


@dataclass(frozen=True)
class Matched:
    key: str
    slots: dict[str, str]


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _pattern(template: str) -> re.Pattern[str]:
    parts = _SLOT.split(re.escape(template).replace(r"\{", "{").replace(r"\}", "}"))
    # parts alternates: literal, slot name, literal, slot name, ...
    regex = ""
    for i, part in enumerate(parts):
        # a slot is a name, a room, a time ...: it never runs across the end of a sentence (". "), so a paragraph of
        # several sentences is not mistaken for one phrase with a very long name
        regex += (r"(?P<%s>(?:(?!\.\s).)+?)" % part) if i % 2 else part
    return re.compile(rf"^{regex}$", re.DOTALL)


_PATTERNS: list[tuple[str, re.Pattern[str]]] = [(k, _pattern(v["en"])) for k, v in PHRASES.items()]
_PLAIN = {_norm(v["en"]): k for k, v in PHRASES.items() if "{" not in v["en"]}


def match(english: str) -> Matched | None:
    """Is this English sentence one of the curated phrases (possibly with its slots filled in)?"""
    text = _norm(english)
    if (key := _PLAIN.get(text)) is not None:
        return Matched(key, {})
    for key, pattern in _PATTERNS:
        if "{" in PHRASES[key]["en"] and (m := pattern.match(text)):
            return Matched(key, m.groupdict())
    return None


def render(key: str, lang: str, **slots: str) -> str:
    return PHRASES[key].get(lang, PHRASES[key]["en"]).format(**slots)


def phrase_keys() -> list[str]:
    return list(PHRASES)


if __name__ == "__main__":  # for the native-speaker review: every phrase, side by side
    import sys

    sys.stdout.reconfigure(encoding="utf-8")
    for k, v in PHRASES.items():
        print(f"\n[{k}]")
        for lang, text in v.items():
            print(f"  {lang}: {text}")

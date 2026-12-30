"""Title filter. Finance roles in, obvious non-matches out; when unsure, keep."""
from __future__ import annotations

import re

from .text import clean_text

INCLUDE = re.compile(r"""
    \b(
      (equity|equities|investment|investments|credit|sell[- ]?side|buy[- ]?side|fundamental|macro(economic)?|economic|thematic|esg|fixed\ income|quant(itative)?
         |financial|institutional|company|sector|industry|securities|markets?|commodit(y|ies)|derivatives?|technical|fund|manager|private\ markets?)\s+(and\s+\w+\s+)?research
     |research\s+(senior\s+|junior\s+|lead\s+)?(analyst|associate|intern|manager|head|specialist|trainee|director|vp|avp|lead|consultant|executive)
     |research(er)?$|^research\b
     |(investment|equity|equities|valuations?|credit|portfolio|fund|private\ equity|venture(\ capital)?|m\s?&\s?a|deals?|transactions?|capital\ markets?|private\ credit
         |private\ markets?|alternatives?|ratings?|mutual\ fund|hedge\ fund|corporate\ finance|structured\ finance|leveraged\ finance|debt|sector|multi[- ]asset
         |real\ estate|infrastructure|project\ finance|financial)\s+(\w+\s+){0,2}(analyst|associate|intern|trainee|principal|vice\ president|specialist|modell?er)
     |valuations?|valuer|fairness\ opinion
     |transactions?\s+(advisory|services|support|diligence|tax)|deals?\s+(advisory|execution|origination|value|strategy)|financial\ due\ diligence|due\ diligence|\bfdd\b
     |m\s?&\s?a\b|mergers?\b|acquisitions\b|corporate\ development|corporate\ finance|capital\ advisory|debt\ advisory|restructuring|turnaround|insolvency
     |investment\ bank(ing|er)|\bibd?\b|i-?banking|capital\ markets?|\becm\b|\bdcm\b|leveraged\ finance|\blev\s?fin\b|coverage|syndicat(e|ion)
     |private\ (equity|credit|debt|capital|markets?)|growth\ equity|buyouts?|fund\ of\ funds|secondaries|venture(s)?(\ capital|\ partner|\ debt)?|\bvc\b
     |investments?\s+(team|manager|management|director|principal|partner|officer|strategy|strategist|advis\w+|professional|specialist|counsel?lor|lead|head|committee|solutions|risk|product|consultant|executive|writer)
     |investments$|^investments?\b|(vp|avp|director|head|manager|principal|associate|analyst|intern)\b[\s,:|/(-]+(of\s+)?(\w+\s+)?investments?
     |portfolio\s+(manager|management|construction|strategist|monitoring|advis\w+|specialist|risk|analytics|counsell?or|associate|review)|asset\ (management|allocation)|fund\s+(manager|management|analyst|research|selection|raising|analysis)|fundraising
     |family\ office|wealth\ (research|advisory|management\ analyst)|alternative\ investments?|hedge\ funds?|pms\b|aif\b
     |credit\s+(research|analyst|analysis|rating|ratings|risk|associate|officer|underwrit\w+|strateg\w+|investments?|portfolio)|ratings?\s+(analyst|associate)|(analyst|associate|manager)\b.*\bratings\b|structured\ finance|project\ finance
     |financial\s+(analyst|model\w*|analysis)|(merchant|corporate|wholesale)\s+bank(ing|er)|equity\s+(strategist|analyst|strategy|derivatives|capital)|equities\b|economist
     |quant(itative)?\s+(research\w*|analyst|strategist|trader|modell?er)|(investment|equity|credit|macro|rates|fx|market|portfolio|quant\w*|desk|fixed\ income|commodit\w+|multi[- ]asset|research|economic)\s+strategist|index\s+(research|analyst)|fixed\ income|special\ situations|distressed
     |business\ valuation|commercial\ due\ diligence|strategy\ (and|&)\ transactions|\bsat\b|pitch\ ?books?|esg\s+(analyst|research|associate)|sustainab\w+\s+(research|invest\w+)
    )
""", re.I | re.X)

# Generic titles that only mean "investment role" at an investment firm.
GENERIC = re.compile(r"^(senior\s+|sr\.?\s+|junior\s+|jr\.?\s+|summer\s+|off[- ]?cycle\s+|lead\s+)*(analyst|associate|principal|vice president|vp|avp|intern(ship)?|analyst intern"
                     r"|associate vice president|assistant vice president|partner|eir|entrepreneur in residence|fellow|platform associate)"
                     r"(\s*(program(me)?|trainee|intern))?(\s*[-–,(|/].*)?$", re.I)
INVESTMENT_FIRMS = re.compile(r"\b(vc funds|pe funds|ib boutiques|amcs|family offices)", re.I)

EXCLUDE = re.compile(r"""
    \b(
      software|developer|programmer|full[- ]?stack|front[- ]?end|back[- ]?end|dev\s?ops|sre|site\ reliability|sdet|qa|test(er|ing)?\ (engineer|analyst|lead)|data\ (engineer|architect|scien\w+)
     |(cloud|network|security|systems?|platform|infrastructure|machine\ learning|ml|ai|java|python|\.net|ui|ux|application|support|production|site|civil|electrical|mechanical|quantitative\ developer|research)\s+(engineer(ing)?|developer|architect|administrator)
     |engineer(ing)?|architect|cyber\w*|scrum|helpdesk|information\ (technology|security)|\bIT\s+(support|audit|manager|analyst|risk|project)|application\ support|production\ support|tech(nology)?\ (lead|audit|risk)
     |human\ resources?|\bhr\b|recruit(er|ing|ment)|talent\ (acquisition|partner|management)|payroll|people\ (partner|operations|ops)
     |(inside|field|direct|channel|retail|regional|area|branch|counter|corporate|digital|enterprise|agency|insurance|loan|product|zonal|cluster|institutional|equity|equities|fund|trade)\s+sales|sales\s+(manager|executive|officer|associate|representative|head|director|lead|trader|specialist|support|analyst|enablement|development|consultant|engineer|coach|advis\w+|assistant|team)|^sales\b|sales$|pre-?sales|telecall\w*|business\ development|relationship\ (manager|officer|executive|associate)|dealer
     |customer\s+(service|support|care|success|experience)|client\s+(service|servicing|onboarding|support|success)|contact\ cent(er|re)|call\ cent(er|re)|teller|cashier|receptionist|front\ desk
     |operations?|\bops\b|back\ office|middle\ office|settlements?|reconciliations?|trade\ support|kyc|aml|anti[- ]money|onboarding|fund\ account\w+|transfer\ agency|corporate\ actions
     |accounts?\s+(payable|receivable|executive|assistant|manager|officer)|accountant|accounting|bookkeep\w+|general\ ledger|controllership|financial\ control\w*|financial\ report\w+
     |internal\ audit\w*|statutory\ audit\w*|external\ audit\w*|audit(or|ing)?|assurance|tax(ation)?|gst|transfer\ pricing|company\ secretar\w+|paralegal|legal\ counsel|litigation
     |marketing|brand|graphic|content\ writer|copywriter|social\ media|seo|public\ relations|communications|event(s)?\ (manager|coordinator)|video|photograph\w*
     |(ai|ml|nlp|llm|security|threat|vulnerability|dark\ web|web|legal|product|design|people|policy|applied|academic|patent|talent|cancer|drug|health\w*)\ research\w*
     |market\ research|user\ research\w*|ux\ research\w*|clinical|medical|pharma\w*|laborator\w+|biolog\w+|chemis\w+|nurse|physician|r\s?&\s?d|scientist|postdoc\w*|consumer\ (insights|research)
     |admin(istrat\w+)?|executive\ assistant|personal\ assistant|secretary|office\ (manager|assistant|boy)|facilit(y|ies)|housekeep\w*|driver|security\ guard|procurement|supply\ chain|warehouse|logistics
     |recover(y|ies)|it\ asset|tech\ analyst|production\ management|credit\ (support|documentation|control|bureau|card|cards|officer|admin\w*|operations|processing|manager\ -\ (retail|housing))|cards?\ portfolio
     |collections?|claims|actuar\w+|underwriter|insurance|mortgage|home\ loans?|personal\ loans?|gold\ loan|vehicle\ loans?|sme\ loans|branch\s+(manager|head|operations)|call(er|ing)
     |product\s+(owner|manager|designer|management|marketing)|project\s+(coordinator|manager)|program(me)?\s+manager|business\ analyst|data\ entry|data\ analyst|power\ bi|trainer|teacher|tutor|faculty|instructor
     |merchandis\w+|store\ manager|property\ manager|land\ acquisition|customer\ acquisition|user\ acquisition|merchant\ acquisition|client\ acquisition|lease|leasing|construction|merger\ of\ data
    )\b
""", re.I | re.X)

# Unambiguous finance phrases that win over an exclusion ("Tax M&A advisory", "Financial due diligence - assurance").
STRONG = re.compile(r"""
    \b(equity\ research|equities\ research|investment\ research|credit\ research|financial\ due\ diligence|valuations?|transaction\ (advisory|services)|deal\ advisory
      |investment\ (banking\ )?(analyst|associate)|private\ equity|venture\ capital|m\s?&\s?a\b|mergers\ (and|&)\ acquisitions|corporate\ finance|portfolio\ (analyst|manager)
      |family\ office|fund\ analyst|research\ (analyst|associate)|investment\ banking|capital\ markets)
""", re.I | re.X)
# These are never wanted even next to a strong phrase ("Software Engineer, Investment Banking").
HARD = re.compile(r"""
    \b(software\ (engineer\w*|develop\w*|test\w*)|developer|programmer|full[- ]?stack|front[- ]?end|back[- ]?end|dev\s?ops|sre|engineer(ing)?|architect|scrum|cyber\w*|data\ scien\w+|application\ support|production\ support
      |technology\ (lead|manager|audit|risk|operations|support)|tech\ lead|human\ resources?|\bhr\b|recruit(er|ing|ment)|talent\ acquisition|sales|telecall\w*|dealer|relationship\ manager|operations?|\bops\b|middle\ office|back\ office
      |settlements?|reconciliation\w*|kyc|aml|onboarding|customer|client\ servic\w+|account(ant|ing)|audit(or|ing)?|market\ research|(user|ai|ml|llm|security|threat|vulnerability|dark\ web)\ research\w*|clinical|marketing|executive\ assistant
      |administrative|secretary|product\ (owner|manager|management)|project\ manager|program(me)?\ manager|business\ analyst|legal|counsel|paralegal|compliance|payroll|scientist|quality\ assurance|trade\ support|teller
      |micro\s?finance|personal\ loans?|business\ loans?|farmer\w*|(credit\ )?cards?|unsecured\ lending|branch\ banking|rb|rl|rpmg|credit\ maint\w*|credit\ vetting|email\ channel|crm|channel\ lead
      |investor\ charter|jobs\ page|awards?|event\ registration|expense\ \w+|reg(ulatory)?\ reporting|statutory\ reporting|gl\ reporting|workday|financial\ crime|investigations?
      |technical\ (delivery|implementation)|client\ implementation|data\ governance|intelligent\ automation|organi[sz]ation\ \w+|branch)\b
""", re.I | re.X)
HARD_CASED = re.compile(r"\bIT (support|audit|manager|risk|project|analyst)\b")


def is_relevant(title: str, company_category: str = "") -> bool:
    text = clean_text(title)
    if not text:
        return False
    hard = HARD.search(text) or HARD_CASED.search(text)
    if not INCLUDE.search(text):
        return bool(GENERIC.match(text) and INVESTMENT_FIRMS.search(company_category) and not hard and not EXCLUDE.search(text))
    if hard:
        # "Audit" or "tax" beside real advisory work is not audit-only.
        return bool(re.search(r"financial due diligence|equity research|(valuation|transaction advisory|deal advisory|m\s?&\s?a).*(tax|audit|accounting)"
                              r"|(tax|audit|accounting).*(valuation|transaction advisory|deal advisory|m\s?&\s?a)", text, re.I)
                    and not re.search(r"engineer|developer|software|sales|recruit|\bhr\b|operations", text, re.I))
    return bool(STRONG.search(text) or not EXCLUDE.search(text))

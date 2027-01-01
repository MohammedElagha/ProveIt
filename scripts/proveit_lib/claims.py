"""Find completion claims in what the implementer left behind: messages, commits, changed prose and new comments.

Fixed patterns, no model. The text is data under review: a match is something to assess, never evidence.
"explicit" claims state that something is complete, "ambiguous" ones are hedged or limited.
Descriptions of behavior, instructions, questions and admissions ("not tested") are not claims.
A statement with two claims ("fixed the filter and all tests pass") is listed as two. The search is never exhaustive.
"""
from __future__ import annotations

import re
from typing import Dict, Iterable, List, Optional

from .redact import redact
from .util import clean_text, one_line

LIMIT = 200
UNMATCHED_LIMIT = 40
PROSE = re.compile(r"\.(?:md|markdown|rst|txt|adoc)$|(?:^|/)(?:CHANGELOG|CHANGES|NOTES|README|HISTORY|TO-?DO|STATUS)$", re.I)
CODE = re.compile(r"\.(?:py|rb|sh|php|js|jsx|mjs|cjs|ts|tsx|vue|go|rs|java|kt|cs|c|h|cc|cpp|hpp|swift|scala|css|scss|sql|ya?ml|toml|html|tf|lua)$", re.I)
_COMMENT = re.compile(r'^\s*(?://+!?|#+(?!!)|/\*+|\*+/?|--|<!--|"""|\'\'\'|;;)\s?(.*?)(?:\*/|-->|"""|\'\'\')?\s*$')
_BULLET = re.compile(r"^\s*(?:[-*+•]|\d+[.)])\s+")
_SENTENCE = re.compile(r"(?<=[.!?؟])\s+(?=[\"'(\[*`]*[A-Z0-9\u0600-\u06ff✅])")

_DID = (r"(?:implemented|added|fixed|completed|finished|resolved|updated|refactored|created|removed|migrated|integrated|delivered|"
        r"tested|verified|validated|confirmed|wired(?: up)?|optimi[sz]ed)")
_STATE = r"(?:complete[d]?|done|finished|implemented|met|satisfied|fulfilled|delivered|covered|addressed|resolved)"
_ALL = [re.compile(p, re.I) for p in (
    r"\b(?:all|every|each)\b[^.;]{0,40}?\b(?:requirements?|criteria|criterion|tasks?|items?|features?|steps?|to-?dos?)\b[^.;]{0,30}?\b%s\b" % _STATE,
    r"\beverything\b[^.;]{0,30}?\b(?:%s|works?|working)\b" % _STATE,
    r"^(?:done|finished)\s*[—–:,-](?!\s*(?:true|false|null|\d)\b)", r"^(?:(?:status:|the|this|my)\s+)?(?:(?:task|work|job|implementation|feature|request|it|that)\s+)?(?:(?:is|are|has been)\s+)?(?:now\s+)?(?:all\s+|fully\s+|100\s?%\s+)?(?:done|complete[d]?|finished)$",
    r"\bready (?:to (?:merge|ship)|for (?:merge|merging|review|release))\b",
    r"\b(?:all|every|each|both)\b[^.;]{0,40}?\b(?:milestones?|deliverables?|(?:edge |corner |test )?cases|branches|bugs|issues|tickets|endpoints|stories|goals|phases|parts|checks?|points)\b[^.;]{0,30}?\b(?:is|are|was|were|been)\b[^.;]{0,15}?\b(?:%s|fixed|handled|reached|achieved|closed|tested|supported)\b" % _STATE,
    r"\bnothing(?: else| more)? (?:is |was )?(?:left|remains|missing|open)\b", r"^(?:and )?(?:that['’]s|you['’]re|we['’]re|you are|we are|it['’]s) (?:all )?(?:set|done|everything)$", r"\bmission accomplished\b",
    r"(?:^|\s)كل شيء (?:\S+ )?(?:جاهز|يعمل|مكتمل|تم|منجز)", r"(?:^|\s)(?:المشروع|العمل|المهمة|الميزة|التنفيذ) (?:الآن )?(?:مكتملة?|منجزة?|جاهزة?)(?=\s|$)", r"(?:انتهيت|انتهينا|فرغت|تم الانتهاء) من (?:تنفيذ |إنجاز )?(?:المهمة|العمل|المشروع|كل|جميع)",
    r"(?:جميع|كل|كافة) (?:المتطلبات|المهام|البنود)[^.،]{0,30}(?:مكتملة|منفذة|منجزة|تم(?:ت)?|اكتملت)", r"^(?:تم(?:ت المهمة| العمل| الإنجاز)?|اكتمل(?:ت المهمة| العمل)?)$", r"جاهز(?:ة)? (?:للدمج|للمراجعة|للإصدار)")]
_TESTS = [re.compile(p, re.I) for p in (
    r"\b(?:tests?|specs?|test suite|suite|ci|pipeline|checks)\b(?: suite| cases| run)?(?: (?:are|is|now|all|still|also|have|has|successfully))*\s+(?:pass(?:es|ed|ing)?|green|succeed(?:s|ed)?)\b(?!\s+(?:the|an?|in|to|through|its?|by|on to|this)\b)",
    r"\b(?:all|every|each)\b[^.;]{0,30}?\b(?:tests?|specs?|checks?)\b(?: (?:in|of|from|on|listed|that) [^.;,]{1,40}?)? (?:now |still |also |successfully )*(?:pass(?:es|ed)?|succeed(?:s|ed)?|(?:are|is) (?:green|passing|clean))(?: (?:in|on) (?!to\b)[^.;]{1,60})?$",
    r"\bsuite\b,[^.;]{0,60}, (?:now |still )?(?:passes|is green)\b", r"\bpass(?:es|ed) the (?:\w+ ){0,3}(?:suite|tests)\b", r"\b(?:lint(?:er|ing)?|type[- ]?checks?|tests)\b[^.;]{0,30}\b(?:is|are) (?:all |now )*(?:clean|green|happy|passing)\b",
    r"^(?:0|no|zero) (?:test )?(?:failures?|failing tests?)\b",
    r"\b\d+(?:\s*/\s*\d+)?\s+(?:tests? )?pass(?:ed|ing)\b", r"\bit (?:all |now |still )?passes$", r"\bpass(?:es|ed)? all (?:the )?(?:\w+ )?tests\b",
    r"(?:جميع|كل|كافة)? ?الاختبارات[^.،]{0,20}(?:تنجح|ناجحة|نجحت|اجتازت|تمر(?: بنجاح)?)|نجحت (?:جميع |كل )?الاختبارات")]
_SPECIFIC = [re.compile(p, re.I) for p in (
    r"(?<!is )(?<!are )(?<!be )(?<!being )(?<!gets )(?<!get )\b(?:verified|tested|validated|confirmed|benchmarked)\b(?: (?:it|this|them|manually|locally|successfully))*\s*(?:by hand|by running|with|against|that|on|in|using|under|end[- ]to[- ]end|manually|locally|successfully|:)(?=\W|$)",
    r"(?<!is )(?<!are )(?<!be )\bchecked (?:on|with|by hand|manually|against|that)\b",
    r"\bfully (?:[\w.-]+ ){0,3}?(?:implemented|tested|functional|working|covered|compliant|compatible|supported|operational|integrated|automated|responsive|accessible)\b",
    r"\b100\s?% (?:test |code |branch )?(?:coverage|covered|complete|tested|working)\b", r"\b(?:production|prod)[- ]ready\b|\bready (?:for (?:production|deployment|use)|to (?:deploy|use|go))\b",
    r"\bnow works?\b|\b(?:is|are) now (?:working|fixed|implemented|complete|resolved|supported|available)\b",
    r"(?<!how it )(?<!how this )(?<!how )\bworks?(?: (?:now$|as (?:expected|intended|requested|specified|designed)|(?:correctly|properly|perfectly|flawlessly|end[- ]to[- ]end)\b.*|(?:on|in|for|with) (?:all|every|any)\b.*).*)$",
    r"^(?!.*\bhow\b).*[^\s] works$",
    r"\b(?:i|we)(?:['’]ve| have)?(?: also| now| just| successfully| fully| manually)* %s\b" % _DID, r"\b(?:has|have) (?:now |also |all |already )*been (?:\w+ly )?%s\b" % _DID,
    r"\b(?:bug|issue|error|problem|crash|leak|race condition|regression)s? (?:is|are|was|were) (?:now |all |finally )*(?:fixed|resolved|solved|gone)\b",
    r"\b(?:runs?|builds?|compiles?) (?:cleanly|successfully|without (?:any )?(?:errors?|warnings?))\b", r"\bsuccessfully %s\b" % _DID, r"\b(?:no|zero|without(?: any)?) (?:known |remaining |new )*(?:regressions?|breaking changes?|side effects?)\b", r"\bno (?:known|open|remaining) (?:issues?|bugs?|problems?|errors?)\b",
    r"\b(?:has|have) (?:now |also |all |already )*been (?:\w+ly )?(?:achieved|reached|met|eliminated|deployed)\b",
    r"^[^:|]{2,60}(?::| [-–—])\s+(?:done|complete[d]?|finished|implemented|fixed|resolved|passed|working|مكتملة?|منجزة?|جاهزة?|تمت?)$", r"^(?:this|it) is (?:now )?(?:complete[d]?|finished|done|tested|fixed)(?=$|,| and\b)",
    r"^(?:the|this|our) (?:[\w-]+ ){1,4}(?:is|are) (?:now |fully )?(?:complete[d]?|finished|done)$", r"^(?:\w+(?:,| and) ){0,2}(?:tested|verified|reviewed|approved) (?:and \w+ )?by (?:two|three|\d+|our|hand|the (?:\w+ )?(?:team|reviewers?|customers?|users?))\b", r"^(?:\w+-)?(?:tested|verified) (?:with|on|against|in|under)\b", r"^\w+ (?:verified|tested|confirmed):",
    r"\bcovered by (?:\w+ ){0,2}tests?\b", r"^(?:now )?implemented (?:as|according to|per|exactly)\b", r"\b(?:used|running|runs|live|deployed) in production\b", r"\bno longer (?:occurs?|happens?|appears?|crash(?:es)?|fails?|leaks?|reproduc\w+)\b",
    r"(?<!لم )(?:^|\s|و)تم(?:ت)? (?:تنفيذ|إضافة|إصلاح|إكمال|اختبار|التحقق|إنجاز|تحديث|إنشاء|حذف|حل|الانتهاء|تطوير|تحسين|نقل|استبدال|ربط|تفعيل|نشر|تعديل|بناء|كتابة|فحص|مراجعة|تطبيق|دعم|توثيق)",
    r"(?:^|\s)و?[يت]عمل(?:ان|ون)? [^.،]{0,20}?(?:الآن|كما هو متوقع|كما هو مطلوب|بشكل (?:صحيح|ممتاز|جيد|سليم|كامل|طبيعي)|بنجاح|بلا مشاكل|دون (?:أخطاء|مشاكل))", r"(?:لا|ولا) (?:توجد|يوجد) (?:أي )?(?:أخطاء|خطأ|مشاكل|مشكلات|أعطال)")]
# Only in a message, where a sentence in the past tense is about the work that was just done.
_ADVERB = r"(?:(?:also|now|just|then|finally|all|fully|again|still|already|both|\w+ly) )*"
_IRREGULAR = (r"(?:(?:re)?(?:made|wrote|built|set|ran|did|drew|wound)|split|put|brought|cut|sped|took|gave|got rid|went (?:through|over)|drove|taught|hid|dug|broke (?:up|out|down)|chose|sent|shut|swept|threw|tore|bound|laid|"
              r"left out|dealt with|kept|met|saw to|swapped)")
_PARTICIPLE = r"(?:[a-z]{2,}ed|(?:re)?(?:written|built|made|set|run|done|drawn)|split|put|cut|sent|taken (?:out|care of)|broken (?:up|down)|driven|shown|hidden|sped up|brought|swept|kept|met)"
# Verbs whose past tense reports no result.
_NO_RESULT = (r"(?:tried|noticed|found|stopped|started|used|assumed|decided|wanted|needed|planned|looked|failed|skipped|attempted|asked|expected|hoped|considered|discovered|encountered|learned|reali[sz]ed|suggested|struggled|paused|waited|"
              r"omitted|ignored|proposed|required|based|related|blocked|limited|estimated|supposed|unused|unchanged|postponed|deferred|opened|need|embed|feed|speed|seed|indeed|exceed|proceed|missed|crashed|agreed|guessed|believed|"
              r"mentioned|liked|talked|wondered|worried|received|named|called|recommended|intended|remained|happened|did (?:not|nothing)|delayed|caused|killed|requested|reported|interrupted|cancell?ed|scheduled|aborted|disconnected|denied|refused|"
              r"owned|surprised|confused|depended|involved|located|designed|stored)")
_PAST = r"(?!%s\b)(?:(?:[a-z]{2,}-)?[a-z]{2,}ed|%s)" % (_NO_RESULT, _IRREGULAR)
_RESULT = (r"(?:complete|done|finished|ready|in place|live|online|working(?! on)|functional|operational|(?:up and )?running|passing|green|clean|correct|stable|gone|available|usable|accessible|(?:much |far |a lot )?(?:faster|smaller|simpler|shorter|cleaner|lighter|quicker|safer|easier)|responsive|good to go|up to date|in sync|"
           r"in(?: too| as well)?$|" + _PARTICIPLE + ")")
_GOOD = r"(?:correctly|properly|flawlessly|reliably|fine|well|normally|smoothly|cleanly|perfectly|successfully|as (?:expected|intended|before|requested)|end[- ]to[- ]end)"
_AR_I = (r"(?:أضف|أصلح|أنشأ|انتهي|أكمل|نفذ|نفّذ|اختبر|تحقق|حدث|حدّث|حذف|أنجز|كتب|بني|ربط|عدل|عدّل|حسن|حسّن|نقل|استبدل|طور|طوّر|فحص|راجع|جرب|جرّب|فعل|فعّل|نشر|وثق|وثّق|أزل|حلل|طبق|طبّق|عالج|بدل|بدّل|تأكد|رفع|دمج|جعل|غير|غيّر|نظف|نظّف|صحح|صحّح|أعد|قسم|قسّم|ضبط|"
         r"أدخل|وضع|ثبت|ثبّت|بسط|بسّط|سرع|سرّع|ألغي|شغل|شغّل|فصل|وحد|وحّد|أغلق|أكد|أرسل)(?:ت|نا)")
_MESSAGE = [re.compile(p, re.I) for p in (
    # What was done.
    r"\b(?:i|we)(?:['’]ve| have)? %s%s\b" % (_ADVERB, _PAST),
    r"^(?:and |then )?%s%s\b(?! (?:by|\w+ (?:is|are|was|were|can|will|must)|(?:is|are|was|were|can|will|must))\b)" % (_ADVERB, _PAST),
    r"(?:\b(?:is|are|was|were|has been|have been|got|gets?)|['’]s|['’]re) %s(?!%s\b)%s(?=\W|$)(?! (?:when|if|once|until|for each|wrong)\b)" % (_ADVERB, _NO_RESULT, _RESULT),
    # What is different now.
    r"\b(?:can|could) (?:now|finally)\b", r"\b(?:can(?:not|['’]t)|does(?: not|n['’]t)|do(?: not|n['’]t)) (?:\w+ ){1,4}any ?more\b", r"^new (?!.*\b(?:should|must|will|can|need)\b)\S",
    # Statements about all cases, a state that is back, a measurement.
    r"^(?:and )?(?:all|every|each|both|no|none of)\b(?!.*\b(?:that|which|who) (?:is|are|was|were)\b)(?=.*\b(?:is|are|has|have|[a-z]{3,}s|show|return|give|use|accept|open|arrive|produce|respond)\b)", r"\b(?:again|for everyone|(?:at|on) the first (?:try|attempt|run)|without (?:a|an|any)|with (?:no|zero))\b(?! \w+ed\b)",
    r"\b(?:in|within|under|at|only|just) (?:about |around )?(?:\d[\d.,]*\s?(?:ms|µs|s|sec\w*|min\w*|[kmg]b)|(?:a (?:few )?)?(?:milli)?seconds?)\b", r"\b\d+ (?:of|out of|/) \d+\b", r"\b(?:(?:exactly )?the same|identical) (?:\w+ )?(?:data|results?|output|numbers?|totals?|values?|as)\b|\bidentical\b",
    r"\bfrom [^.;]{0,25}?\d[^.;]{0,20}? to [^.;]{0,20}?\d", r"\b(?:is|are) (?:now )?(?:on|off|history|possible|in the \w+)(?: (?:for|from|by default|with)\b.*)?$", r"\byou(?:['’]ll| will| can) find (?:the|a|it|them)\b", r"\bi got (?:the |it |all |every)",
    r"\bnow\b(?! (?:let|we need|on|and|to|fail\w*|broken)\b)", r"\b(?:finally|any ?more|any longer|no longer|from now on|once and for all)\b",
    r"\b(?:as (?:you )?(?:asked|requested|wanted|agreed|discussed|specified|described|planned)|like you (?:asked|wanted)|you asked for)\b",
    r"^(?:this|that|it|the (?:change|patch|fix|update|commit|pr)|which) %s(?:fixes|solves|resolves|addresses|closes|completes|eliminates|covers|satisfies|removes|makes|takes care of)\b" % _ADVERB,
    r"\d[^.;]{0,25} (?:instead of|rather than|compared (?:to|with)|down from|up from) ", r"\b(?:\d+(?:[.,]\d+)?\s?(?:%|x|times|percent)|twice|half|much|far|significantly) (?:as |the )?(?:faster|smaller|fewer|less|quicker|lighter|fast|shorter|size|better)\b",
    r"\bfrom [^.;]{0,15}?\d[^.;]{0,20}? to [^.;]{0,10}?\d", r"\bcoverage\b[^.;]{0,20}\d",
    # That it is right.
    r"^(?!.*\b(?:how|that|which|who)\b).*(?<!\bthe )(?<!\ba )\bwork(?:s|ed)?\b(?! (?:on|as|through)\b)(?!-)", r"\b%s$|\b[a-z]{2,}(?:s|ed) (?:\S+ ){0,3}%s\b" % (_GOOD, _GOOD), r"\bin (?:under|less than) (?:a|an|one|\d+)\b",
    r"\bwithout (?:any )?(?:\w+ )?(?:errors?|warnings?|problems?|issues?|crash\w*|slowing|losing|fail\w*)\b", r"\b(?:match(?:es)?|agrees? with|(?:is|are) (?:identical|equal) to) (?:the|all|our|your|what)\b", r"\b(?:adds?|checks?|lines?|holds?) (?:up|out)\b",
    r"\b(?:tests?|specs?|build|checks?|suite|(?:all|both) of them|they)\b(?: \w+){0,2} (?:pass(?:es|ed)?|succeed(?:s|ed)?)\b", r"\b(?:no|zero|0) (?:\w+ ){0,2}(?:errors?|warnings?|failures?|failing tests?|leftovers?|duplicates?|regressions?|todos?)\b",
    # Arabic
    r"(?:^|\s)و?%s(?=\s|$)" % _AR_I, r"(?:^|\s)و?(?:قمت|قمنا) ب", r"(?:^|\s)و?(?:انتهى|انتهت|اكتملت?|نجحت?|اختفى|اختفت|زالت?|تحسنت?|أصبحت?|صارت?|باتت?) \S+", r"(?:^|\s)لم [يت]عد(?=\s)", r"(?:^|\s)و?تم(?:ت)? \S+",
    r"^(?:\S+ ){1,3}[يت]عمل(?=\s|$)|^[يت]عمل(?:ان|ون)? (?:جميع|كل)", r"(?:^|\s)(?:الآن|بنجاح|كما طلبت|كما هو مطلوب|كما اتفقنا)(?=\s|$)", r"(?:^|\s)(?:و?هو |و?هي )?(?:مكتملة?|منتهية?|منجزة?|جاهزة?|محلولة|ناجحة?|مدعومة?|مغلقة?|صحيحة?|سليمة?|متاحة?|متوفرة?|مفعلة?|مفعّلة?)(?: بالكامل| تماماً| تماما)?$")]
# A message also says what is wrong or still open.
_PROBLEM = re.compile(r"\b(?:missing|broken|wrong|unclear|gave up|red|crash(?:es|ing)|hangs?|stuck|lost|not enough|too (?:slow|many|large)|slow with|error (?:is|was|occurs)|timed out|interrupted|still (?:need|open|to do|working on|fail\w*))\b|(?:^|\s)(?:ما زالت?|ما زال|لا يزال|لا تزال|سيتم|سوف)(?=\s)", re.I)
_HEDGED = [re.compile(p, re.I) for p in (
    r"\b(?:should|seems? to|appears? to|ought to)(?: \w+){0,2} (?:work|pass|be (?:done|fixed|complete|ok|okay|fine|working|ready|resolved))\b",
    r"\b(?:mostly|almost|nearly|partially|partly|largely|basically|more or less) (?:done|complete[d]?|finished|working|works|implemented|tested|ready|covered|fixed)\b",
    r"\b(?:should|probably|hopefully|likely)(?: \w+){0,2} (?:fix|resolve|solve)(?:e?[sd])?\b",
    r"\bi (?:think|believe|guess|assume)\b.*\b(?:done|complete[d]?|finished|fixed|works?|working|passes|pass|ready)\b",
    r"\b(?:all|most|the) (?:\w+ )?tests? (?:should|seem|appear)\b", r"\b(?:looks?|sounds?|seems?|appears?) (?:to be )?(?:good|fine|ok(?:ay)?|right|correct|complete|done|finished|ready)\b",
    r"\bshould (?:now |all |also )*(?:be|cover|handle|work|hold|do|run|load|stay|behave|start|show|catch|stop|prevent)\b", r"\bi (?:think|believe|guess|assume|suppose) (?:that )?(?:this|it|that|the|all|every\w*|we have)\b(?!.*\b(?:should|could|would|needs?|must|better|not)\b)", r"\b(?:might|may|could|ought to|must) (?:have |already |now )*(?:be (?:enough|fixed|done|fast enough|ok|fine|good)|fix\w*|solve\w*|resolve\w*|help|cover)\b",
    r"\b(?:seems?|appears?|looks) (?:to be )?(?:\w+ly )?(?:stable|faster|better|solid|normal|consistent|clean|gone|happy|healthy)\b", r"\b(?:confident|optimistic|(?:pretty|fairly|quite|almost) sure)\b", r"\bmost of (?:it|them|the)\b[^.;]{0,40}\b(?:done|works?|pass(?:es)?|finished|complete|ready)\b",
    r"يفترض أن|من المفترض أن|شبه (?:مكتمل|جاهز|منته)|(?:أعتقد|أظن|يبدو|أتوقع)(?: أن|\s)")]
_REPAIRED = re.compile(r"\b(?:fixed|repaired|resolved|solved|removed|corrected|handled|eliminated|replaced|restored|added)\b.*|\b(?:\w+ ){0,3}(?:is|are) (?:gone|fixed|resolved|solved)\b", re.I)
_LIMITED = re.compile(r"\b(?:except|apart from|other than|aside from|although|though|however|but|only|most|unless|if)\b|باستثناء|لكن|ما عدا", re.I)
# Absences that are good news, so their "no" is not a denial.
_GOOD_NO = re.compile(r"\bno longer\b|\b(?:can(?:not|['’]t)|does(?: not|n['’]t)|do(?: not|n['’]t)|is(?: not|n['’]t)) (?:\w+ ){1,4}any ?more\b|\bno (?:failing tests|leftovers?|duplicates?|regressions?)\b|لم [يت]عد|\bnothing(?: else| more)? (?:is |was )?(?:left|remains|missing|open)\b|\b(?:0|zero|no) (?:\w+ )?(?:failures?|fail(?:ed|ing)?|errors?|warnings?)\b|\bwithout (?:any )?fail\w*|(?:لا|ولا) (?:توجد|يوجد) (?:أي )?(?:أخطاء|خطأ|مشاكل|مشكلات|أعطال)", re.I)
_DOUBT = re.compile(r"\b(?:should|probably|likely|presumably|hopefully|i (?:think|believe|guess|assume)|seems?|appears?|in theory|as far as|mostly|almost|nearly|at least (?:in|on|for|with)|partially|partly|largely|roughly|approximately|(?<!\d)[1-9]?\d(?:[.,]\d+)?\s?% of|on my machine|as far as|confident|(?:pretty|fairly|quite) sure|"
                    r"except|apart from|other than|aside from|although|however|but|only|most of|some of|untested|pending|(?<!at )once|(?<!^)after(?! \d)|when)\b|باستثناء|ربما|غالباً|غالبا|تقريباً|تقريبا|لكن|أعتقد|أظن|يبدو|معظم|أغلب|بعض", re.I)
_INSTRUCTION = re.compile(r"\b(?:if|unless|until|whether|ensure[sd]?|make sure|must|needs? to|has to|have to|to be|be|please|to-?do|fix-?me|returns?|raises?|throws?|will|would|can|cannot|verify that|check that|expects?|assert\w*|"
                          r"wait(?:s|ing)? for|requires?|let'?s|before|want(?:s|ed)?)\b|(?:^|\s)(?:إذا|يجب|تأكد|سوف|سيتم|عندما|قبل)(?=\s)", re.I)
_DENIAL = re.compile(r"\b(?:not|never|cannot|nothing|none|nobody|yet to|un(?:able|finished)|fail(?:s|ed|ing)?|incomplete)\b|n['’]t\b|(?:^|\s)(?:لم|لا|ليس|ليست|غير|لن)(?=\s)", re.I)


_CONDITION = re.compile(r"(?:if|unless|when|whenever|once|as soon as|set (?:the|a|an|your)|إذا|عندما)\b", re.I)


def key(text: str) -> str:
    """The words of a statement, for recognizing the same one in another place."""
    return " ".join(re.findall(r"[^\W_]+", text.lower()))


def same(first: str, second: str) -> bool:
    """Equal wording, or one statement quoted inside the other. Similar wording is not enough."""
    a, b = sorted((key(first), key(second)), key=len)
    return bool(a) and (a == b or (len(a.split()) >= 4 and " %s " % a in " %s " % b))


def _first(patterns, text):
    return min((m for m in (p.search(text) for p in patterns) if m), key=lambda m: m.start(), default=None)


def classify(sentence: str, message: bool = False, ticked: bool = False) -> Optional[Dict]:
    """{kind, scopes} of one sentence, or None if it claims nothing."""
    text = re.sub(r"[*_`~]+|^[#>\s]+|[✅✔☑🎉]", "", sentence).strip().rstrip(".!:؛،, ").strip()
    if not text or sentence.rstrip().endswith(("?", "؟")) or _CONDITION.match(text):
        return None
    hits = {"requirements": _first(_ALL, text), "tests": _first(_TESTS, text), "specific": _first(_SPECIFIC, text)}
    if message and not hits["specific"] and not _PROBLEM.search(_GOOD_NO.sub("", re.sub(_REPAIRED, "", text))):
        hits["specific"] = _first(_MESSAGE, text)
    hits = {scope: hit for scope, hit in hits.items() if hit}
    hedge = _first(_HEDGED, text) if message else None
    if not hits and not hedge:
        return {"kind": "ambiguous" if _DOUBT.search(text) else "explicit", "scopes": ["specific"]} if ticked and not _DENIAL.search(text) else None
    first = min(list(hits.values()) + ([hedge] if hedge else []), key=lambda m: m.start())
    before, inside = text[:first.start()], first.group(0)
    if _DENIAL.search(_GOOD_NO.sub("", before[-40:] + inside)) and not hedge:
        return None
    if (_INSTRUCTION.search(before) or re.search(r"\bhow\b|\b(?:when|once|until|as soon as)\b[^,]*$|\b(?:that|which|who) (?:is|are|was|were|has|have|been|already| )*$", before, re.I)
            or re.search(r"\b(?:must|needs? to|has to|have to|to be)\b", inside, re.I)) and not hedge:
        return None
    if not hits:
        return {"kind": "ambiguous", "scopes": ["specific"]}
    if hedge or _DOUBT.search(text) or _DENIAL.search(_GOOD_NO.sub("", text[first.end():])):
        return {"kind": "ambiguous", "scopes": sorted(hits)}
    if "specific" in hits and ("requirements" in hits or "tests" in hits):
        # "I fixed it and all tests pass" says more than the general part, so a reviewer has to look at it.
        general = [h for s, h in hits.items() if s != "specific"]
        if all(h.start() <= hits["specific"].start() and hits["specific"].end() <= h.end() for h in general):
            del hits["specific"]
    return {"kind": "explicit", "scopes": sorted(hits)}


_BOUNDARY = re.compile(r"[,،]?\s+(?:and|then|plus)\s+|[,،]\s+|\s+(?=و[^\W\d_]{2,})", re.I)


def _parts(sentence: str, message: bool, ticked: bool) -> List:
    """(text, classification) of each claim in one sentence. It is divided only where both sides claim something."""
    pieces = [p for p in re.split(r"\s*[;؛]\s+", sentence) if p.strip()]
    if len(pieces) > 1 and len(sentence) <= 600:
        return [found for piece in pieces for found in _parts(piece, message, ticked)]
    whole = classify(sentence, message, ticked)
    if not whole or len(sentence) > 600 or whole["scopes"] and "specific" not in whole["scopes"] or (whole["kind"] == "ambiguous" and _LIMITED.search(sentence)):
        return [(sentence, whole)] if whole else []
    for cut in _BOUNDARY.finditer(sentence):
        left, right = sentence[:cut.start()], sentence[cut.end():]
        if len(left.split()) < (2 if re.search("[\u0600-\u06ff]", left) else 3) or len(right.split()) < 2:
            continue
        first = classify(left, message, ticked)
        if not first or first["kind"] != "explicit":
            continue
        rest = re.sub(r"^و(?=[^\W\d_]{2,})", "", right)
        # The next claim has to start right here, not somewhere in the remaining text.
        near = re.split(r"[,،]\s|\s(?:and|then|plus)\s|\s(?=و[^\W\d_]{2,})", rest, 1)[0]
        if classify(near, message) or (len(near.split()) < 3 and classify(rest, message)):
            return [(left, first)] + _parts(rest, message, False)
    return [(sentence, whole)]


_DONE_WORD = r"(?:done|complete[d]?|finished|مكتملة?|منجزة?|المنجز|تم (?:إنجاز|تنفيذ|إكمال))"
_DONE_LEAD = re.compile(r"^(?:(?:tasks?|items?|work|already|status) )?%s(?: (?:tasks?|items?|work|so far|today|ما يلي|التالي))?$" % _DONE_WORD, re.I)
_DID_LEAD = re.compile(r"^(?:(?:here(?:['’]s| is| are) )?(?:a (?:short )?(?:summary|list|overview) of )?(?:what|everything|the things) (?:i|we|was|has been|is|['’]s)\b.*\b(?:did|done|changed|completed|finished|added|fixed|built|implemented|delivered|works|working|new)"
                       r"|what(?: (?:already|now))? works|(?:(?:key|main|summary of(?: the)?|the) )?(?:changes|fixes|improvements|deliverables)(?: made| delivered)?|(?:implemented|fixed|added|delivered|accomplished|what['’]s (?:done|new|working))|i(?:['’]ve| have)? .*\bthe following.*"
                       r"|(?:ما (?:تم|أنجزته|قمت به)|تم (?:إنجاز|تنفيذ|إكمال)|أنجزت|التغييرات|الإنجازات).*)$", re.I)
_OPEN_LEAD = re.compile(r"^(?:(?:what(?:['’]s| is) )?(?:still )?(?:not (?:yet )?\w+|to[- ]?do|remaining|left|open|pending|missing|next|planned|blocked|known|out of scope|future)\b.*|(?:next|remaining|open) .*|(?:المتبقي|لم يتم|الخطوات (?:التالية|القادمة)|ما لم|غير)\b.*)$", re.I)
_STATUS_CELL = re.compile(r"^(?:✅|✔️?|☑️?)?\s*(?:done|complete[d]?|finished|implemented|fixed|passed|مكتملة?|منجزة?|تمت?)$|^(?:✅|✔️?|☑️?)$", re.I)


def _sentences(lines: Iterable[str], message: bool = False):
    """(sentence, whether its place says it is done) with wrapped lines joined. Code blocks and quotations are left out.

    A ticked box, a "done" cell of a table and a list below "Completed:" say so. A list below "To do:" is skipped.
    """
    fence, block, ticked, context = False, [], False, ""

    def flush():
        text = " ".join(block)
        block.clear()
        return [(s, ticked) for s in _SENTENCE.split(text) if s.strip()]

    for raw in lines:
        line = clean_text(raw).rstrip()
        if re.match(r"^\s*(?:```|~~~)", line):
            yield from flush()
            fence = not fence
            continue
        bullet = _BULLET.match(line)
        heading = line.lstrip().startswith("#")
        if fence or not line.strip() or bullet or heading or line.lstrip().startswith((">", "|")):
            yield from flush()
            ticked = False
        if fence or not line.strip() or line.lstrip().startswith(">"):
            continue
        if line.lstrip().startswith("|"):
            cells = [re.sub(r"[*_`]", "", c).strip() for c in line.strip().strip("|").split("|")]
            if len(cells) > 1 and cells[0] and not _STATUS_CELL.match(cells[0]) and any(_STATUS_CELL.match(c) for c in cells[1:]):
                yield " — ".join(c for c in cells if c), True
            continue
        title = re.sub(r"^[#\s]+|[*_`]|✅", "", line).strip()
        if heading or (title.endswith((":", "：")) and not bullet):
            title = title.rstrip(":： ")
            context = "open" if _OPEN_LEAD.match(title) else "done" if _DONE_LEAD.match(title) or (message and _DID_LEAD.match(title)) else ""
            if context:
                yield from flush()
                continue
        elif not bullet and not block:
            context = ""  # a paragraph ends the list
        if bullet:
            line = line[bullet.end():]
            box = re.match(r"\[( |x|X)\]\s+", line)
            if (box and box.group(1) == " ") or context == "open":
                continue
            if box:
                line = line[box.end():]
            ticked = bool(box) or context == "done" or (message and line.startswith(("✅", "✔", "☑")))
        block.append(line.strip())
        if heading:
            yield from flush()
    yield from flush()


def find(lines: Iterable[str], source: str, message: bool = False) -> List[Dict]:
    out = []
    for sentence, ticked in _sentences(lines, message):
        for text, found in _parts(_BULLET.sub("", sentence).strip(), message, ticked):
            out.append(dict(found, text=redact(one_line(text.lstrip("#> "), 300))[0], sources=[source]))
    return out


def _comments(lines: List[str]) -> Iterable[str]:
    """The text of comments and documentation strings; every other line becomes empty, which ends a sentence."""
    closing, previous = "", ""
    for number, line in enumerate(lines):
        text = line.strip()
        if closing:
            inside, _, after = text.partition(closing)
            closing = "" if closing in text else closing
            yield re.sub(r"^\*+\s?", "", inside)
            previous = text
            continue
        match = _COMMENT.match(line)
        opener = re.match(r'^[rRuU]?("""|\'\'\'|/\*)', text)
        if opener:
            end = "*/" if opener.group(1) == "/*" else opener.group(1)
            body = text[opener.end():]
            # Alone on a line, quotes may also be the end of a string whose start is not part of the change.
            starts = body or end == "*/" or not previous or previous.endswith(":")
            if starts and end not in body and any(end in later for later in lines[number + 1:]):
                closing = end
                yield body.lstrip("*! ")
                previous = text
                continue
        yield match.group(1).lstrip("#* ") if match else ""
        previous = text


def in_file(path: str, added: List[str]) -> Optional[List[Dict]]:
    """Claims in the lines added to one file, or None if the kind of file is not read."""
    if PROSE.search(path):
        return find(added, path)
    if CODE.search(path):
        return find(_comments(added), path)
    return None


def unmatched(lines: Iterable[str]) -> List[str]:
    """Other statements of a message. They may still say that something works, so a reader should see them."""
    out = []
    for sentence, ticked in _sentences(lines, True):
        text = sentence.strip()
        if (len(text.split()) >= 3 and not text.endswith(("?", "؟", ":")) and not _parts(text, True, ticked) and not _CONDITION.match(text)
                and not _INSTRUCTION.search(text) and not _DENIAL.search(_GOOD_NO.sub("", text)) and not _PROBLEM.search(text)):
            out.append(redact(one_line(text, 300))[0])
    return out


def combine(groups: Iterable[List[Dict]], others: Iterable[str] = ()) -> Dict:
    """One numbered list without repetitions."""
    out: Dict[str, Dict] = {}
    for claim in (c for group in groups for c in group):
        known = out.setdefault(key(claim["text"]), claim)
        if known is not claim:
            known["sources"] += [s for s in claim["sources"] if s not in known["sources"]]
            known["kind"] = min(known["kind"], claim["kind"], key=("explicit", "ambiguous").index)
    items = [dict(id="X%03d" % n, **c) for n, c in enumerate(out.values(), 1)]
    return {"claims": items[:LIMIT], "not_listed": max(0, len(items) - LIMIT), "unmatched": list(dict.fromkeys(others))[:UNMATCHED_LIMIT]}

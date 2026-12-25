// İş Radarı paneli: API-dən məlumatı götürüb ekrana çıxarır. Hesablamanı API edir.
const INTERVIEW_MIN = 70;
const LEVELS = { intern: "Intern", junior: "Junior", middle: "Middle", senior: "Senior" };
const range = (min, max) => (min === max ? `${min}` : `${min}–${max}`);

function experienceText({ experience_min: min, experience_max: max }) {
  if (min == null && max == null) return null;
  if (!max) return min ? `ən azı ${min} il` : "tələb olunmur";
  return min == null ? `ən çoxu ${max} il` : `${range(min, max)} il`;
}

function ageText({ age_min: min, age_max: max }) {
  if (min == null && max == null) return null;
  if (max == null) return `ən azı ${min}`;
  return min == null ? `ən çoxu ${max}` : range(min, max);
}

const STATUSES = ["göndərildi", "cavab gözlənilir", "müsahibə", "rədd"];
const KINDS = { technical: "Texniki", gap: "Boşluq", behavioral: "Davranış" };

const RADAR_LIMIT = 24; // radarda ən yüksək ballı neçə vakansiya görünür

const $ = (id) => document.getElementById(id);
const state = { vacancies: [], selected: null, user: null, found: null }; // found: son internet axtarışı

// ---------- Köməkçilər ----------

// Element yaradır. Mətn həmişə textContent ilə yazılır: vakansiya mətnindəki HTML kod kimi işləmir.
function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter((c) => c !== null && c !== undefined));
  return node;
}

async function api(path, options = {}) {
  const response = await fetch(path, options);
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status === 401 && state.user) location.reload(); // girişin vaxtı bitib: giriş səhifəsi açılır
    const detail = data?.detail;
    // Sahə düzgün yazılmayıbsa, səbəb siyahı kimi gəlir: birincisini göstəririk.
    const message = Array.isArray(detail) ? detail[0]?.msg?.match(/^Value error, (.+)/)?.[1] : detail;
    throw new Error(message || `Xəta: ${response.status}`);
  }
  return data;
}

const sendJson = (method, body) => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

let toastTimer;
function toast(message) {
  $("toast").textContent = message;
  $("toast").hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => ($("toast").hidden = true), 6000);
}

// Gemini cavabı bir neçə saniyə çəkir: düyməni bağlayır, xətanı göstərir.
async function busy(button, label, work) {
  const original = button.textContent;
  button.disabled = true;
  button.textContent = label;
  try {
    await work();
  } catch (error) {
    toast(error.message);
  } finally {
    button.disabled = false;
    button.textContent = original;
  }
}

// Yalnız http(s) linkləri açılır.
function safeLink(url) {
  return /^https?:\/\//i.test(url || "") && URL.canParse(url)
    ? el("a", { href: url, target: "_blank", rel: "noopener noreferrer", textContent: `Elana bax: ${new URL(url).hostname.replace(/^www\./, "")}` })
    : null;
}

// Balın rəng qrupu. Rəqəm həmişə yanında yazılır, rəng yalnız köməkdir.
function band(score) {
  if (score == null) return "";
  if (score >= INTERVIEW_MIN) return "high";
  return score >= 40 ? "mid" : "low";
}

// ---------- Vakansiyalar ----------

async function loadVacancies() {
  const [found, roles, vacancies, matches, applications] = await Promise.all([
    api("/found"),
    api("/roles"),
    api("/vacancies"),
    api("/matches?limit=1000"),
    api("/applications"),
  ]);
  state.found = found;
  $("scope").hidden = !found;
  renderRoles(roles);
  const matchById = new Map(matches.map((m) => [m.vacancy_id, m]));
  const applicationById = new Map(applications.map((a) => [a.vacancy_id, a]));
  state.vacancies = vacancies
    .map((v) => ({ ...v, match: matchById.get(v.id), application: applicationById.get(v.id) }))
    .sort((a, b) => (b.match?.score ?? -1) - (a.match?.score ?? -1));
  renderList();
  renderDetail();
}

function selectVacancy(id) {
  state.selected = id;
  renderList();
  renderDetail();
  $("vacancy-detail").scrollTop = 0;
  if (matchMedia("(max-width: 820px)").matches) $("vacancy-detail").scrollIntoView({ behavior: "smooth" });
}

// Başqa bölmədən vakansiyanı açır.
function resetFilters() {
  $("scope").value = "all";
  $("fit").value = "0"; // yeni əlavə olunan vakansiya balı az olsa da görünsün
  $("level").value = "";
  $("age-ok").checked = $("level-ok").checked = false;
}

async function showVacancy(id) {
  resetFilters();
  state.selected = id;
  await openTab("vacancies");
}

// Nöqtənin yeri, faizlə. Mərkəzdən məsafə baldan gəlir. Bucağın mənası yoxdur:
// 72 bucaqdan qonşularına ən uzaq olanı seçirik ki, nöqtələr üst-üstə düşməsin.
function placeDots(scores) {
  const placed = [];
  for (const score of scores) {
    const distance = 5 + ((100 - score) / 100) * 42;
    let best = null;
    for (let step = 0; step < 72; step++) {
      const angle = (step * 5 * Math.PI) / 180;
      const spot = { x: 50 + distance * Math.sin(angle), y: 50 - distance * Math.cos(angle) };
      spot.gap = Math.min(...placed.map((p) => Math.hypot(p.x - spot.x, p.y - spot.y)), 100);
      if (!best || spot.gap > best.gap) best = spot;
    }
    placed.push(best);
  }
  return placed;
}

function renderRadar(visible) {
  const scored = visible.filter((v) => v.match).slice(0, RADAR_LIMIT);
  const caption = $("radar-caption");
  const hint = scored.length ? "Mərkəzə nə qədər yaxındırsa, sənə o qədər uyğundur. İç dairə: 70 və yuxarı." : "Qiymətləndirilmiş vakansiya burada görünəcək.";
  caption.textContent = hint;

  const spots = placeDots(scored.map((v) => v.match.score));
  const dots = scored.map((v, index) => {
    const dot = el("button", {
      type: "button",
      className: `dot ${band(v.match.score)}`,
      textContent: v.match.score,
      ariaLabel: `${v.title}, bal ${v.match.score}`,
    });
    dot.style.left = `${spots[index].x}%`;
    dot.style.top = `${spots[index].y}%`;
    dot.setAttribute("aria-pressed", v.id === state.selected);
    dot.onmouseenter = dot.onfocus = () => (caption.textContent = [v.title, v.company].filter(Boolean).join(", "));
    dot.onmouseleave = dot.onblur = () => (caption.textContent = hint);
    dot.onclick = () => selectVacancy(v.id);
    return dot;
  });

  // Şüa yalnız siyahı dəyişəndə fırlanır, hər klikdə yox.
  const key = scored.map((v) => `${v.id}:${v.match.score}`).join();
  const sweep = key && key !== state.radarKey ? el("div", { className: "sweep" }) : null;
  state.radarKey = key;
  $("radar").replaceChildren(...[sweep, ...dots].filter(Boolean));
}

// Siyahıda yalnız elanda yazılanlar göstərilir, tam forması sağdakı hissədədir.
function requirementLine(vacancy) {
  const experience = experienceText(vacancy);
  const age = ageText(vacancy);
  const parts = [experience && `Təcrübə: ${experience}`, age && `Yaş: ${age}`].filter(Boolean);
  return parts.length ? el("div", { className: "small", textContent: parts.join(" · ") }) : null;
}

function suspicionNote(vacancy) {
  if (vacancy.suspicion_level === "şübhəli") return el("div", { className: "small bad", textContent: "⚠ Şübhəli" });
  if (vacancy.suspicion_level === "diqqət") return el("div", { className: "small warn", textContent: "⚠ Diqqət" });
  return null;
}

function renderList() {
  const levels = $("level").value;
  for (const kind of ["age", "level"]) {
    const none = !state.vacancies.some((v) => v[`${kind}_warning`]);
    $(`${kind}-filter`).hidden = none;
    if (none) $(`${kind}-ok`).checked = false;
  }
  const online = state.found && $("scope").value === "found" ? new Set(state.found.ids) : null;
  const pool = online ? state.vacancies.filter((v) => online.has(v.id)) : state.vacancies;
  const visible = pool.filter(
    (v) =>
      (v.match?.score ?? 100) >= Number($("fit").value) && // balı hələ yoxdursa, gizlətmirik
      (!$("age-ok").checked || !v.age_warning) &&
      (!$("level-ok").checked || !v.level_warning) &&
      (!levels || levels.split(" ").includes(v.seniority)),
  );
  if (!visible.some((v) => v.id === state.selected)) state.selected = visible[0]?.id ?? null;
  $("vacancy-count").textContent = visible.length < pool.length ? `${visible.length} / ${pool.length}` : `${visible.length} vakansiya`;
  renderRadar(visible);
  $("vacancy-list").replaceChildren(
    ...visible.map((v) => {
      const button = el(
        "button",
        { className: "item" },
        el("span", { className: `badge ${band(v.match?.score)}`, textContent: v.match?.score ?? "–" }),
        el(
          "span",
          {},
          el("div", { className: "title", textContent: v.title }),
          el("div", { className: "small muted", textContent: [v.company || "Şirkət yazılmayıb", LEVELS[v.seniority]].filter(Boolean).join(" · ") }),
          requirementLine(v),
          v.application ? el("div", { className: "small", textContent: `Müraciət: ${v.application.status}` }) : null,
          ...[v.level_warning, v.age_warning].filter(Boolean).map((text) => el("div", { className: "small warn", textContent: `⚠ ${text}` })),
          suspicionNote(v),
        ),
      );
      button.setAttribute("aria-current", v.id === state.selected);
      button.onclick = () => selectVacancy(v.id);
      return el("li", {}, button);
    }),
  );
}

function salaryText(v) {
  if (v.salary_min == null && v.salary_max == null) return "Maaş yazılmayıb";
  const range = [v.salary_min, v.salary_max].filter((n) => n != null);
  return `${[...new Set(range)].join("–")} ${v.currency || ""}`.trim();
}

function tagSection(title, items, className = "") {
  return el(
    "div",
    {},
    el("h3", { textContent: title }),
    items.length
      ? el("ul", { className: `tags ${className}` }, ...items.map((s) => el("li", { textContent: s })))
      : el("p", { className: "muted", textContent: "Yoxdur" }),
  );
}

function scoreRing(score) {
  const ring = el("div", { className: `ring ${band(score)}`, textContent: score ?? "–", title: "Uyğunluq balı, 100-dən" });
  // Bir kadr gözləyirik ki, dairə sıfırdan dolsun.
  requestAnimationFrame(() => requestAnimationFrame(() => ring.style.setProperty("--p", score ?? 0)));
  return ring;
}

function renderDetail() {
  const box = $("vacancy-detail");
  const v = state.vacancies.find((item) => item.id === state.selected);
  if (!v) {
    const message = state.vacancies.length
      ? "Bu filtrə uyğun vakansiya yoxdur."
      : "Hələ vakansiya yoxdur. Yuxarıdakı “İnternetdə axtar” düyməsini bas.";
    box.replaceChildren(el("p", { className: "muted", textContent: message }));
    return;
  }

  const facts = [v.company, LEVELS[v.seniority], v.location, v.is_remote ? "Uzaqdan iş" : null, salaryText(v)].filter(Boolean);
  const parts = [
    el(
      "div",
      { className: "detail-head" },
      el("div", {}, el("h2", { textContent: v.title }), el("p", { className: "muted", textContent: facts.join(" · ") }), safeLink(v.source_url)),
      scoreRing(v.match?.score),
    ),
  ];

  parts.push(
    el(
      "dl",
      { className: "facts" },
      ...[
        ["Təcrübə", experienceText(v)],
        ["Yaş", ageText(v)],
      ].map(([name, value]) => el("div", {}, el("dt", { textContent: name }), el("dd", { textContent: value ?? "yazılmayıb" }))),
    ),
  );

  if (v.level_warning) {
    parts.push(
      el(
        "div",
        { className: "notice" },
        el("p", { className: "title", textContent: v.level_warning }),
        el("p", { textContent: "Bal yalnız bacarıqları ölçür, səviyyəni nəzərə almır. Səviyyən səhvdirsə, “Əlavə et” bölməsində dəyiş." }),
      ),
    );
  }

  if (v.age_warning) {
    parts.push(
      el(
        "div",
        { className: "notice" },
        el("p", { className: "title", textContent: v.age_warning }),
        el("p", { textContent: "Bal yalnız bacarıqları ölçür, yaşı nəzərə almır. Vaxt itirməmək üçün müraciətdən əvvəl şirkətdən soruş." }),
      ),
    );
  }

  if (v.match) {
    const { matched, missing } = v.match;
    const total = matched.length + missing.length;
    parts.push(
      tagSection(total ? `Bilirsən: ${total} bacarıqdan ${matched.length}` : "Bilirsən", matched),
      tagSection("Öyrənməli", missing, "missing"),
    );
  } else {
    const score = el("button", { className: "primary", textContent: "Balı hesabla" });
    score.onclick = () =>
      busy(score, "Hesablanır…", async () => {
        await api(`/vacancies/${v.id}/score`, { method: "POST" });
        await loadVacancies();
      });
    parts.push(el("p", { className: "muted", textContent: "Bu vakansiya hələ qiymətləndirilməyib." }), score);
  }

  if (v.suspicion_signals?.length) {
    parts.push(
      el(
        "div",
        { className: "notice" },
        el("p", { className: "title", textContent: `Yoxlama nəticəsi: ${v.suspicion_level}` }),
        ...v.suspicion_signals.map((s) => el("p", { textContent: `${s.label}: “${s.quote}”` })),
      ),
    );
  }

  parts.push(el("h3", { textContent: "Müraciət" }), statusSelect(v.id, v.application?.status, loadVacancies));
  if (v.match) parts.push(...preparation(v));
  parts.push(
    el("details", {}, el("summary", { textContent: "Elanın tam mətni" }), el("div", { className: "text", textContent: v.raw_text })),
  );
  box.replaceChildren(...parts);
}

// Statusu dəyişən siyahı. Alınmasa, əvvəlki status geri qayıdır.
function statusSelect(vacancyId, current, reload) {
  const select = el("select", { ariaLabel: "Müraciətin statusu" });
  if (!current) select.append(el("option", { value: "", textContent: "Müraciət etməmisən" }));
  select.append(...STATUSES.map((s) => el("option", { value: s, textContent: s })));
  select.value = current ?? "";
  select.onchange = async () => {
    try {
      await api(`/vacancies/${vacancyId}/application`, sendJson("PUT", { status: select.value }));
      toast("Status yazıldı.");
      await reload();
    } catch (error) {
      select.value = current ?? "";
      toast(error.message);
    }
  };
  return select;
}

// Müsahibə məşqi: suallar bir-bir gəlir, cavabı əvvəlcə özün deyirsən.
function interviewQuiz(questions) {
  const box = el("div", { className: "quiz" });
  let index = 0;

  function draw() {
    const q = questions[index];
    const answer = el("div", { className: "answer text", textContent: q.sample_answer, hidden: true });
    const reveal = el("button", { className: "primary", textContent: "Nümunə cavabı göstər" });
    reveal.onclick = () => {
      answer.hidden = !answer.hidden;
      reveal.textContent = answer.hidden ? "Nümunə cavabı göstər" : "Cavabı gizlət";
    };
    const back = el("button", { textContent: "Əvvəlki", disabled: index === 0 });
    const next = el("button", { textContent: "Növbəti", disabled: index === questions.length - 1 });
    back.onclick = () => move(-1);
    next.onclick = () => move(1);
    const kind = [KINDS[q.kind] || q.kind, q.skill].filter(Boolean).join(", ");
    box.replaceChildren(
      el("div", { className: "steps" }, ...questions.map((_, i) => el("span", { className: i <= index ? "done" : "" }))),
      el("div", { className: "muted", textContent: `Sual ${index + 1}/${questions.length}. ${kind}` }),
      el("p", { className: "question", textContent: q.question }),
      answer,
      el("div", { className: "row" }, reveal, back, next),
    );
  }

  function move(step) {
    index += step;
    draw();
  }

  draw();
  return box;
}

function preparation(v) {
  const output = el("div");
  const interview = el("button", { textContent: "Müsahibə sualları" });
  const cv = el("button", { textContent: "Uyğun CV" });
  const letter = el("button", { textContent: "Motivasiya məktubu" });

  const allowed = v.match.score >= INTERVIEW_MIN;
  interview.disabled = !allowed;
  interview.onclick = () =>
    busy(interview, "Hazırlanır…", async () => {
      const result = await api(`/vacancies/${v.id}/interview`, { method: "POST" });
      output.replaceChildren(interviewQuiz(result.questions));
      output.scrollIntoView({ block: "nearest", behavior: "smooth" });
    });

  const showDocument = (button, path, title) => () =>
    busy(button, "Yazılır…", async () => {
      const result = await api(`/vacancies/${v.id}/${path}`, { method: "POST" });
      const copy = el("button", { textContent: "Kopyala" });
      copy.onclick = async () => {
        await navigator.clipboard.writeText(result.content);
        toast("Kopyalandı.");
      };
      output.replaceChildren(
        el("h3", { textContent: `${title} (${result.language})` }),
        el("p", { className: "warn", textContent: "Göndərməzdən əvvəl oxu: yalnız real təcrübən yazılmalıdır." }),
        el("div", { className: "text", textContent: result.content }),
        el("p", { style: "margin-top: 16px" }, copy),
      );
    });
  cv.onclick = showDocument(cv, "tailored-cv", "Uyğun CV");
  letter.onclick = showDocument(letter, "cover-letter", "Motivasiya məktubu");

  return [
    el("h3", { textContent: "Hazırlıq" }),
    el("div", { className: "row" }, interview, cv, letter),
    allowed ? null : el("p", { className: "small muted", textContent: `Müsahibə sualları bal ${INTERVIEW_MIN} və yuxarı olanda açılır.` }),
    output,
  ].filter(Boolean);
}

// ---------- Çatmayan bacarıqlar ----------

async function loadSkills() {
  const [skills] = await Promise.all([api("/missing-skills?limit=15"), loadVacancies()]);
  const box = $("skills-chart");
  if (!skills.length) {
    box.replaceChildren(el("p", { className: "muted", textContent: "Hələ məlumat yoxdur. Əvvəl CV yüklə və vakansiyaları qiymətləndir." }));
    return;
  }
  const max = skills[0].count;
  box.replaceChildren(
    ...skills.flatMap((s) => {
      const fill = el("span", { className: "fill" });
      fill.style.width = `${(s.count / max) * 88}%`;
      const row = el(
        "button",
        { type: "button", className: "skill" },
        el("span", { className: "title", textContent: s.skill }),
        el("span", {}, fill, el("span", { textContent: s.count })),
      );
      const wanted = el("div", { className: "wanted", hidden: true });
      for (const v of state.vacancies.filter((item) => item.match?.missing.includes(s.skill))) {
        const link = el("button", { type: "button", className: "link", textContent: [v.title, v.company].filter(Boolean).join(", ") });
        link.onclick = () => showVacancy(v.id);
        wanted.append(link);
      }
      row.setAttribute("aria-expanded", "false");
      row.onclick = () => {
        wanted.hidden = !wanted.hidden;
        row.setAttribute("aria-expanded", !wanted.hidden);
      };
      return [row, wanted];
    }),
  );
}

// ---------- Öyrənmə planı ----------

const allDone = (week) => week.tasks.every((t) => t.done);

// Açıq dərs, açıq qeyd və hələ saxlanmamış qeyd mətnləri. Açar: "həftə-tapşırıq".
const planUi = { lesson: null, note: null, writing: new Set(), drafts: new Map() };

function resetPlanUi() {
  state.openWeeks = null;
  Object.assign(planUi, { lesson: null, note: null });
  planUi.writing.clear();
  planUi.drafts.clear();
  offers.clear();
}

// Dəyişikliklər növbə ilə göndərilir ki, gec gələn cavab yenisini əvəz etməsin.
let planQueue = Promise.resolve();
function patchTask(week, task, change) {
  const planId = state.plan.id;
  const request = planQueue.then(async () => {
    const plan = await api("/learning-plan/task", sendJson("PATCH", { plan_id: planId, week, task, ...change }));
    if (state.plan?.id === planId) state.plan = plan;
  });
  planQueue = request.catch(() => {});
  return request;
}

async function loadPlan() {
  await planQueue;
  [state.plan, state.cvSkills] = await Promise.all([api("/learning-plan"), api("/learned-skills")]);
  resetPlanUi();
  renderPlan();
  await openCoach("planner");
}

function renderPlan() {
  const { plan } = state;
  renderOffers();
  $("plan-form").querySelector("button").textContent = plan ? "Yeni plan yarat" : "Plan yarat";
  if (!plan) {
    $("plan").replaceChildren(el("div", { className: "card" }, el("p", { className: "muted", textContent: "Hələ plan yoxdur. Həftə və saat seçib “Plan yarat”a bas." })));
    return;
  }
  // İlk açılışda yalnız bitməmiş birinci həftə açıq olur, sonra nə açmısansa, o qalır.
  const current = plan.weeks.findIndex((w) => !allDone(w));
  state.openWeeks ??= new Set([current]);

  const tasks = plan.weeks.flatMap((w) => w.tasks);
  const done = tasks.filter((t) => t.done).length;
  const summary = done === tasks.length ? "Planı bitirdin! Yeni bacarıqları CV-nə yaz və CV-ni yenilə." : `Bitib: ${done}/${tasks.length} tapşırıq`;
  // Səhifə yenidən çəkiləndə kursor yerində qalsın.
  const focused = document.activeElement;
  const cursor = focused?.tagName === "TEXTAREA" ? [focused.selectionStart, focused.selectionEnd] : null;
  $("plan").replaceChildren(
    el("p", { className: "title", textContent: summary }),
    el("div", { className: "steps plan-steps" }, ...tasks.map((t) => el("span", { className: t.done ? "done" : "" }))),
    ...plan.weeks.map((week, index) => weekCard(week, index, index === current)),
  );
  const again = focused?.id && !focused.isConnected ? $(focused.id) : null;
  again?.focus({ preventScroll: true });
  if (again && cursor) again.setSelectionRange(...cursor);
}

function weekCard(week, weekIndex, isCurrent) {
  const done = week.tasks.filter((t) => t.done).length;
  const notes = week.tasks.filter((t) => t.note).length;
  const progress = [`${done}/${week.tasks.length}`, notes ? `${notes} qeyd` : null, isCurrent ? "indi bu həftə" : null];
  const card = el(
    "details",
    { className: `card week ${allDone(week) ? "finished" : ""}`, open: state.openWeeks.has(weekIndex) },
    el(
      "summary",
      {},
      el("span", { className: "week-title", textContent: `${weekIndex + 1}. ${week.skill}` }),
      el("span", { className: "muted", textContent: progress.filter(Boolean).join(" · ") }),
    ),
    el("p", { className: "text", textContent: week.goal }),
    el("p", { className: "small muted", textContent: `Bu bacarığı ${week.vacancies} vakansiya istəyir.` }),
    ...week.tasks.map((task, taskIndex) => taskRow(task, weekIndex, taskIndex)),
    el("div", { className: "answer" }, el("div", { className: "title", textContent: "Özünü yoxla" }), el("div", { className: "text", textContent: week.check })),
  );
  const talk = el("button", { type: "button", id: `talk-${weekIndex}`, className: "talk", textContent: "Müsahibədə necə danışım?" });
  talk.onclick = () => openCoach("interview", weekIndex, null, true);
  card.append(talk);
  if (allDone(week)) {
    if (inCv(week.skill)) card.append(el("p", { className: "small in-cv", textContent: "Bu bacarıq CV-ndə var." }));
    else if (isDismissed(weekIndex)) {
      const add = el("button", { type: "button", className: "talk", textContent: "CV-yə əlavə et" });
      add.onclick = () => {
        localStorage.removeItem(offerKey(weekIndex));
        renderPlan();
        $("cv-offers").scrollIntoView({ behavior: "smooth", block: "center" });
      };
      card.append(add);
    }
  }
  card.ontoggle = () => state.openWeeks[card.open ? "add" : "delete"](weekIndex);
  return card;
}

function taskRow(task, week, index) {
  const key = `${week}-${index}`;
  const lessonOpen = planUi.lesson === key;
  const noteOpen = planUi.note === key;

  const box = el("input", { type: "checkbox", id: `done-${key}`, checked: task.done, ariaLabel: `Etdim: ${task.text}` });
  box.onchange = async () => {
    try {
      await patchTask(week, index, { done: box.checked });
      afterTick(week);
    } catch (error) {
      box.checked = task.done;
      toast(error.message);
    }
  };

  const title = el("button", { type: "button", id: `lesson-${key}`, className: "task-title", textContent: task.text });
  title.setAttribute("aria-expanded", lessonOpen);
  title.onclick = () => {
    planUi.lesson = lessonOpen ? null : key;
    renderPlan();
    if (!lessonOpen && !task.lesson) writeLesson(week, index);
  };

  const noteButton = el("button", { type: "button", id: `note-button-${key}`, className: "link", textContent: noteOpen ? "Qeydi bağla" : task.note ? "Qeydi dəyiş" : "Qeyd yaz" });
  noteButton.onclick = async () => {
    planUi.note = noteOpen ? null : key;
    await planQueue; // yazılan qeyd saxlanıb bitsin, sonra göstərilsin
    renderPlan();
    if (!noteOpen) $(`note-${key}`).focus();
  };

  const quizButton = el("button", { type: "button", id: `quiz-${key}`, className: "link", textContent: "Məni yoxla" });
  quizButton.onclick = () => openCoach("quiz", week, index, true);

  return el(
    "div",
    { className: `task ${task.done ? "done" : ""}` },
    box,
    el(
      "div",
      { className: "task-body" },
      title,
      el(
        "div",
        { className: "task-links small" },
        ...task.links.map((l) => el("a", { href: l.url, target: "_blank", rel: "noopener noreferrer", textContent: l.title })),
        noteButton,
        quizButton,
      ),
      noteOpen ? noteEditor(task, week, index) : task.note ? el("p", { className: "note text", textContent: task.note }) : null,
      lessonOpen ? lessonView(task, week, index) : null,
    ),
  );
}

// Qeyd yazdıqca özü saxlanır, düymə basmağa ehtiyac yoxdur.
function noteEditor(task, week, index) {
  const key = `${week}-${index}`;
  const status = el("p", { className: "small muted", textContent: "Yazdıqca özü yadda qalır." });
  status.setAttribute("role", "status");
  const area = el("textarea", {
    id: `note-${key}`,
    rows: 3,
    maxLength: 3000,
    value: planUi.drafts.get(key) ?? task.note,
    placeholder: "Məsələn: burada error qaldı, sonra qayıdacağam",
    ariaLabel: `Qeyd: ${task.text}`,
  });
  let timer;
  const save = async () => {
    clearTimeout(timer);
    const note = planUi.drafts.get(key);
    if (note === undefined) return;
    try {
      await patchTask(week, index, { note: note.trim() });
      if (planUi.drafts.get(key) === note) planUi.drafts.delete(key);
      status.textContent = "Saxlandı.";
    } catch (error) {
      status.textContent = `Saxlanmadı: ${error.message}`;
    }
  };
  area.oninput = () => {
    planUi.drafts.set(key, area.value);
    status.textContent = "Yazılır…";
    clearTimeout(timer);
    timer = setTimeout(save, 700);
  };
  area.onblur = save;
  return el("div", { className: "note-editor" }, area, status);
}

async function writeLesson(week, index, refresh = false) {
  const key = `${week}-${index}`;
  const planId = state.plan.id;
  if (planUi.writing.has(key)) return;
  planUi.writing.add(key);
  renderPlan();
  try {
    await planQueue; // dərs qeydin son halını nəzərə alsın
    const plan = await api("/learning-plan/lesson", sendJson("POST", { plan_id: planId, week, task: index, refresh }));
    await planQueue;
    // Yalnız bu tapşırığı yeniləyirik: dərs yazılarkən başqa tapşırıq qeyd oluna bilər.
    if (state.plan?.id === planId) {
      const { lesson, links } = plan.weeks[week].tasks[index];
      Object.assign(state.plan.weeks[week].tasks[index], { lesson, links });
    }
  } catch (error) {
    toast(error.message);
  }
  planUi.writing.delete(key);
  if (state.plan?.id === planId) renderPlan();
}

function lessonView(task, week, index) {
  const { lesson } = task;
  const writing = planUi.writing.has(`${week}-${index}`);
  const again = el("button", { type: "button", id: `write-${week}-${index}`, disabled: writing, textContent: writing ? "Dərs yazılır…" : lesson ? "Dərsi yenidən yaz" : "Dərsi yaz" });
  again.onclick = () => writeLesson(week, index, Boolean(lesson));
  if (!lesson) {
    const message = writing ? "Gemini dərsi yazır. Bu, yarım dəqiqəyə qədər çəkə bilər." : "Dərs hələ yazılmayıb.";
    return el("div", { className: "lesson" }, el("p", { textContent: message }), again);
  }
  return el(
    "div",
    { className: "lesson" },
    el("p", { className: "text", textContent: lesson.summary }),
    ...lesson.sections.flatMap((s) => [
      el("h3", { textContent: s.title }),
      el("p", { className: "text", textContent: s.text }),
      s.code ? el("code", { textContent: s.code }) : null,
    ]),
    lesson.mistakes.length ? el("h3", { textContent: "Tez-tez olan səhvlər" }) : null,
    lesson.mistakes.length ? el("ul", {}, ...lesson.mistakes.map((m) => el("li", { textContent: m }))) : null,
    el("p", { className: "small muted", textContent: "Dərsi Gemini yazıb, səhv ola bilər. İlişsən, qeydə xətanı yaz və dərsi yenidən yazdır: qeydin nəzərə alınır. Qeydə parol və açar yazma." }),
    again,
  );
}

// ---------- Öyrəndiyini CV-yə əlavə etmək ----------

// Həftə nömrəsi -> {line, tasks, checked} (təsdiq gözləyir) və ya {done, line, changes} (əlavə olunub).
const offers = new Map();
const offerKey = (week) => `cv-offer-later-${state.plan.id}-${week}`;
const isDismissed = (week) => localStorage.getItem(offerKey(week)) !== null;
const inCv = (skill) => state.cvSkills.known.some((s) => s.toLowerCase() === skill.toLowerCase());

function afterTick(week) {
  const finished = allDone(state.plan.weeks[week]);
  if (finished) state.openWeeks.add(week + 1); // növbəti həftə açılır
  renderPlan();
  if (finished && $("cv-offers").children.length) $("cv-offers").scrollIntoView({ behavior: "smooth", block: "center" });
}

function renderOffers() {
  const weeks = state.plan?.weeks ?? [];
  const cards = weeks.flatMap((week, index) => {
    const offer = offers.get(index);
    if (offer?.done) return [addedCard(week, index, offer)];
    if (!allDone(week) || inCv(week.skill) || isDismissed(index)) return [];
    return [offer ? confirmCard(week, index, offer) : offerCard(week, index)];
  });
  $("cv-offers").replaceChildren(...cards);
}

function offerCard(week, index) {
  const yes = el("button", { type: "button", className: "primary", textContent: "Bəli, mətnini hazırla" });
  const later = el("button", { type: "button", textContent: "Hələ yox" });
  yes.onclick = () =>
    busy(yes, "Yazılır…", async () => {
      offers.set(index, await api("/learning-plan/cv-line", sendJson("POST", { plan_id: state.plan.id, week: index })));
      renderOffers();
    });
  later.onclick = () => {
    localStorage.setItem(offerKey(index), "1");
    renderPlan();
  };
  return el(
    "div",
    { className: "offer" },
    el("h3", { textContent: `Yeni bacarıq öyrəndin: ${week.skill}` }),
    el("p", { textContent: "Bu həftənin bütün tapşırıqları bitib. CV-nə əlavə edim? Balların da yenilənəcək." }),
    el("div", { className: "row" }, yes, later),
  );
}

function confirmCard(week, index, offer) {
  const area = el("textarea", { rows: 3, maxLength: 500, value: offer.line, ariaLabel: `CV cümləsi: ${week.skill}` });
  area.oninput = () => (offer.line = area.value);
  const add = el("button", { type: "button", className: "primary", textContent: "CV-yə əlavə et" });
  const cancel = el("button", { type: "button", textContent: "Ləğv et" });
  add.onclick = () => {
    if (offer.line.trim().length < 5) return toast("Əvvəl cümləni yaz.");
    busy(add, "Əlavə olunur, ballar hesablanır…", async () => {
      const planId = state.plan.id;
      const change = await api("/learned-skills", sendJson("POST", { plan_id: planId, week: index, line: offer.line }));
      const { changes, error } = await rescore(change.rescored);
      state.cvSkills = await api("/learned-skills");
      if (state.plan?.id !== planId) return;
      offers.set(index, { done: true, line: change.line, changes, error });
      renderPlan();
    });
  };
  cancel.onclick = () => {
    offers.delete(index);
    renderOffers();
  };
  const checked = offer.checked
    ? `Köməkçinin yoxlamasından ${offer.tasks} tapşırıqdan ${offer.checked}-də keçmisən.`
    : "Köməkçi səni bu mövzuda hələ yoxlamayıb. Müsahibədə soruşa bilərlər, əvvəl “Məni yoxla” ilə özünü sına.";
  return el(
    "div",
    { className: "offer" },
    el("h3", { textContent: `CV-yə belə yazılacaq: ${week.skill}` }),
    area,
    el("p", { textContent: "Oxu və düzəlt: yalnız həqiqətən etdiyin yazılmalıdır." }),
    el("p", { className: "small", textContent: checked }),
    el("div", { className: "row" }, add, cancel),
  );
}

function addedCard(week, index, offer) {
  const copy = el("button", { type: "button", textContent: "Cümləni kopyala" });
  copy.onclick = async () => {
    await navigator.clipboard.writeText(offer.line);
    toast("Kopyalandı.");
  };
  const close = el("button", { type: "button", textContent: "Bağla" });
  close.onclick = () => {
    offers.delete(index);
    renderOffers();
  };
  return el(
    "div",
    { className: "offer" },
    el("h3", { textContent: `${week.skill} CV-nə əlavə olundu` }),
    offer.changes.length ? el("ul", {}, ...offer.changes.map((c) => el("li", { textContent: `${c.title}: ${c.old_score} → ${c.score}` }))) : null,
    offer.error ? el("p", { className: "bad", textContent: `Bəzi ballar hesablanmadı, növbəti yoxlamada təkrar cəhd olunacaq. ${offer.error}` }) : null,
    el("p", { textContent: "Kompüterindəki PDF dəyişmir. Şirkətə öz faylını göndərirsənsə, bu cümləni ora da yaz." }),
    el("p", { className: "text", textContent: offer.line }),
    el("div", { className: "row" }, copy, close),
  );
}

// Dəyişən vakansiyaların balını yenidən hesablayır, köhnə və yeni balı qaytarır.
async function rescore(vacancies) {
  if (!vacancies.length) return { changes: [], error: null };
  const { errors } = await api("/process-new", { method: "POST" });
  const scores = new Map((await api("/matches?limit=1000")).map((m) => [m.vacancy_id, m.score]));
  const changes = vacancies
    .filter((v) => scores.has(v.vacancy_id))
    .map((v) => ({ ...v, score: scores.get(v.vacancy_id) }))
    .sort((a, b) => b.score - a.score);
  return { changes, error: errors[0] || null };
}

// ---------- Planın köməkçisi ----------

const COACH_MODES = {
  planner: {
    topic: () => "Nədən başlayım?",
    hello: "Neçə saatın var? Tiklərinə və qeydlərinə baxıb nə edəcəyini deyim.",
    placeholder: "Məsələn: bu gün 2 saatım var",
    chips: ["1 saatım var", "3 saatım var", "Harada qalmışam?"],
  },
  quiz: { topic: (week, task) => `Yoxlama: ${week.tasks[task].text}`, placeholder: "Cavabını öz sözlərinlə yaz", chips: ["Bilmirəm"] },
  interview: { topic: (week) => `Müsahibə: ${week.skill}`, placeholder: "Məsələn: daha qısa yaz", chips: ["Daha qısa yaz", "İngiliscə yaz"] },
};
let coach = null; // açıq söhbət

async function openCoach(mode, week = null, task = null, jump = false) {
  coach = { mode, week, task, planId: state.plan?.id, messages: [], finished: false, passed: null, busy: false };
  $("coach-input").value = "";
  renderCoach();
  if (!state.plan) return;
  if (jump) $("coach").scrollIntoView({ behavior: "smooth", block: "nearest" });
  await askCoach({});
}

// Mesajı göndərir. Boş sorğu saxlanmış söhbəti gətirir və ya yenisini başladır.
async function askCoach({ message = null, restart = false }) {
  const chat = coach;
  if (chat.busy) return;
  const before = chat.messages;
  chat.busy = true;
  chat.error = null;
  chat.messages = restart ? [] : message ? [...before, { role: "user", text: message, picks: [] }] : before;
  renderCoach();
  try {
    await planQueue; // köməkçi tiklərin və qeydlərin son halını görsün
    const body = { plan_id: chat.planId, mode: chat.mode, week: chat.week, task: chat.task, message, restart };
    Object.assign(chat, await api("/learning-plan/coach", sendJson("POST", body)));
  } catch (error) {
    Object.assign(chat, { messages: before, error: error.message });
    if (chat === coach && message && !$("coach-input").value) $("coach-input").value = message;
  }
  chat.busy = false;
  if (chat === coach) renderCoach(); // bu arada başqa söhbət açılmayıbsa
}

function renderCoach() {
  $("coach").hidden = !state.plan;
  if (!state.plan) return;
  const mode = COACH_MODES[coach.mode];
  const started = coach.messages.length > 0;
  $("coach-topic").textContent = mode.topic(state.plan.weeks[coach.week], coach.task);

  const bubbles = coach.messages.map((m) =>
    el("div", { className: `bubble ${m.role}` }, el("div", { className: "text", textContent: m.text }), ...m.picks.map(pickButton)),
  );
  if (mode.hello && !started) bubbles.unshift(el("div", { className: "bubble bot", textContent: mode.hello }));
  if (coach.busy && (started || coach.mode !== "planner")) bubbles.push(el("div", { className: "bubble bot muted", textContent: "Yazır…" }));
  if (coach.error) bubbles.push(el("p", { className: "bad", textContent: coach.error }));
  $("coach-log").replaceChildren(...bubbles);
  $("coach-log").scrollTop = $("coach-log").scrollHeight;

  const actions = [];
  const action = (text, work) => {
    const button = el("button", { type: "button", textContent: text, disabled: coach.busy });
    button.onclick = work;
    actions.push(button);
  };
  const task = coach.mode === "quiz" ? state.plan.weeks[coach.week].tasks[coach.task] : null;
  if (coach.passed && !task.done) action("Tik qoy", tickFromCoach);
  if (coach.finished) action("Yenidən yoxla", () => askCoach({ restart: true }));
  else if (started || coach.mode === "planner") for (const chip of mode.chips) action(chip, () => askCoach({ message: chip }));
  else if (coach.error) action("Yenidən cəhd et", () => askCoach({}));
  if (coach.mode === "interview" && started) action("Yenidən hazırla", () => askCoach({ restart: true }));
  if (coach.mode !== "planner") action("Nədən başlayım?", () => openCoach("planner"));
  $("coach-actions").replaceChildren(...actions);

  $("coach-form").hidden = coach.finished || (!started && coach.mode !== "planner");
  $("coach-form").querySelector("button").disabled = coach.busy;
  $("coach-input").placeholder = mode.placeholder;
}

// Köməkçinin seçdiyi tapşırığa aparır.
function pickButton({ week, task }) {
  const button = el("button", { type: "button", className: "link", textContent: `${week + 1}.${task + 1} ${state.plan.weeks[week].tasks[task].text}` });
  button.onclick = () => {
    state.openWeeks.add(week);
    renderPlan();
    const title = $(`lesson-${week}-${task}`);
    title.scrollIntoView({ behavior: "smooth", block: "center" });
    title.focus({ preventScroll: true });
  };
  return button;
}

async function tickFromCoach() {
  try {
    const { week, task } = coach;
    await patchTask(week, task, { done: true });
    afterTick(week);
    renderCoach();
  } catch (error) {
    toast(error.message);
  }
}

$("coach-form").onsubmit = (event) => {
  event.preventDefault();
  const message = $("coach-input").value.trim();
  if (!message || coach.busy) return;
  $("coach-input").value = "";
  askCoach({ message });
};
// Enter göndərir, Shift+Enter yeni sətir açır.
$("coach-input").onkeydown = (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $("coach-form").requestSubmit();
  }
};

$("plan-form").onsubmit = async (event) => {
  event.preventDefault();
  const started = state.plan?.weeks.some((w) => w.tasks.some((t) => t.done || t.note || t.lesson));
  if (started && !confirm("Yeni plan köhnəsini əvəz edəcək, işarələrin, qeydlərin, dərslərin və köməkçi ilə söhbətin silinəcək. Davam edək?")) return;
  await busy(event.submitter, "Plan yazılır…", async () => {
    const body = { weeks: Number($("plan-weeks").value), hours_per_week: Number($("plan-hours").value) };
    state.plan = await api("/learning-plan", sendJson("POST", body));
    resetPlanUi();
  });
  renderPlan();
  if (state.plan && coach?.planId !== state.plan.id) await openCoach("planner");
};

// ---------- Müraciətlər ----------

async function loadApplications() {
  const applications = await api("/applications");
  $("application-board").replaceChildren(
    ...STATUSES.map((status) => {
      const items = applications.filter((a) => a.status === status);
      const waiting = status === "göndərildi" || status === "cavab gözlənilir";
      return el(
        "div",
        { className: "lane" },
        el("h3", {}, el("span", { textContent: status[0].toLocaleUpperCase("az") + status.slice(1) }), el("span", { textContent: items.length })),
        ...items.map((a) => {
          const open = el("button", { type: "button", className: "link", textContent: a.title });
          open.onclick = () => showVacancy(a.vacancy_id);
          const late = waiting && a.days_in_status >= 7;
          return el(
            "div",
            { className: "ticket" },
            open,
            a.company ? el("div", { className: "small muted", textContent: a.company }) : null,
            el("div", {
              className: late ? "small bad" : "small",
              textContent: (a.days_in_status ? `${a.days_in_status} gündür` : "Bu gün") + (late ? ", soruşmaq vaxtıdır" : ""),
            }),
            a.note ? el("div", { className: "small", textContent: a.note }) : null,
            statusSelect(a.vacancy_id, a.status, loadApplications),
          );
        }),
        items.length ? null : el("p", { className: "muted", textContent: "Boşdur" }),
      );
    }),
  );
}

// ---------- Sual ver ----------

$("chat-form").onsubmit = (event) => {
  event.preventDefault();
  busy(event.submitter, "Axtarılır…", async () => {
    const r = await api("/chat", sendJson("POST", { question: $("chat-question").value }));
    const info = [r.route === "sql" ? "SQL yolu" : "RAG yolu", r.cached ? "cache-dən" : null, `${r.took_ms} ms`];
    $("chat-answer").replaceChildren(
      el(
        "div",
        { className: "card" },
        el("p", { className: "text", textContent: r.answer }),
        el("p", { className: "small muted", textContent: info.filter(Boolean).join(" · ") }),
        r.sources.length ? el("p", { className: "small muted", textContent: "Mənbə: " + r.sources.map((s) => s.title).join(", ") }) : null,
        r.sql ? el("details", {}, el("summary", { textContent: "SQL sorğusu" }), el("code", { textContent: r.sql })) : null,
      ),
    );
  });
};

$("chat-examples").onclick = (event) => {
  if (event.target.tagName !== "BUTTON") return;
  $("chat-question").value = event.target.textContent;
  $("chat-form").requestSubmit($("chat-form").querySelector("button"));
};

// ---------- Əlavə et ----------

async function loadCv() {
  const profile = await api("/profile");
  $("birth-year").value = profile.birth_year ?? "";
  $("my-level").value = profile.level ?? "";
  const { learned } = await api("/learned-skills");
  $("cv-learned").replaceChildren(...(learned.length ? [el("p", { className: "title", textContent: "Plandan əlavə olunanlar" })] : []), ...learned.map(learnedRow));
  try {
    const cv = await api("/cv");
    $("cv-info").textContent = `Hazırkı CV: ${cv.filename}`;
  } catch (error) {
    $("cv-info").textContent = error.message;
  }
}

$("vacancy-form").onsubmit = (event) => {
  event.preventDefault();
  busy(event.submitter, "Oxunur və qiymətləndirilir…", async () => {
    const body = { text: $("vacancy-text").value.trim() || null, source_url: $("vacancy-url").value.trim() || null };
    if (!body.text && !body.source_url) throw new Error("Vakansiyanın linkini və ya mətnini yaz.");
    const result = await api("/vacancies/extract", sendJson("POST", body));
    let errors = [];
    if (!result.duplicate) errors = (await api("/process-new", { method: "POST" })).errors;
    event.target.reset();
    state.selected = result.vacancy.id;
    resetFilters();
    await openTab("vacancies");
    toast(result.duplicate ? "Bu vakansiya artıq bazada var." : errors[0] || "Vakansiya əlavə olundu.");
  });
};

// Axtarılan vəzifələr CV-dən tapılır. İstəmədiyini siyahıdan çıxarmaq olur.
function renderRoles(roles) {
  if (!roles) {
    $("roles").replaceChildren(el("p", { className: "small", textContent: "Vəzifələr CV-ndən ilk axtarışda tapılacaq." }));
    return;
  }
  const again = el("button", { type: "button", className: "link", textContent: "CV-dən yenidən tap" });
  again.onclick = () => busy(again, "Tapılır…", async () => renderRoles(await api("/roles", { method: "POST" })));
  const items = roles.map((role) => {
    const remove = el("button", { type: "button", textContent: "×", ariaLabel: `Axtarma: ${role.title}` });
    remove.onclick = () =>
      busy(remove, "…", async () => {
        const titles = roles.filter((other) => other !== role).map((other) => other.title);
        renderRoles(await api("/roles", sendJson("PUT", { titles })));
      });
    return el("li", { title: `Elanın adında axtarılır: ${role.words.join(", ")}` }, role.title, remove);
  });
  $("roles").replaceChildren(
    roles.length ? "" : el("p", { className: "title", textContent: "Axtarılan vəzifə qalmayıb" }),
    el("ul", { className: "tags" }, ...items),
    again,
  );
}

const SEARCH_STEP = 3; // hər sorğuda neçə elan oxunur ki, nəticələr hissə-hissə görünsün
const SEARCH_PAGES = 12; // bir axtarışda ən çoxu

$("collect-form").onsubmit = (event) => {
  event.preventDefault();
  const button = event.submitter;
  busy(button, "Saytlar yoxlanır…", async () => {
    $("collect-result").replaceChildren();
    const total = { read: 0, added: 0, expired: 0, unclear: 0, waiting: 0 };
    const problems = new Set();
    while (total.read < SEARCH_PAGES) {
      const step = await api(`/collect?limit=${SEARCH_STEP}`, { method: "POST" });
      total.waiting = step.waiting;
      total.added += step.added.length;
      for (const key of ["read", "expired", "unclear"]) total[key] += step[key];
      const { errors } = await api("/process-new", { method: "POST" });
      [...step.errors, ...errors].forEach((error) => problems.add(error));
      $("scope").value = "found";
      await loadVacancies();
      button.textContent = `Axtarılır… ${total.read} elan oxundu`;
      if (!step.waiting || !step.read || errors.length || step.errors.some((error) => error.startsWith("Gemini"))) break;
    }
    const fits = state.vacancies.filter((v) => state.found?.ids.includes(v.id) && v.match?.score >= 40).length;
    const notes = [
      `${total.read} yeni elan oxundu`,
      total.expired ? `${total.expired} elanın vaxtı keçib` : "",
      total.unclear ? `${total.unclear} elanda tələblər yazılmayıb` : "",
      total.waiting ? `${total.waiting} elan qalıb, davam etmək üçün yenidən bas` : "",
    ];
    $("collect-result").replaceChildren(
      el("p", { className: "title", textContent: `Hazırda saytlarda sənə uyğun ${fits} vakansiya var` }),
      el("p", { className: "small", textContent: `${notes.filter(Boolean).join(". ")}.` }),
      ...[...problems].slice(0, 3).map((text) => el("p", { className: "small bad", textContent: text })),
    );
  });
};

function learnedRow(item) {
  const remove = el("button", { type: "button", className: "link", textContent: "Sil", ariaLabel: `Sil: ${item.skill}` });
  remove.onclick = () => {
    if (!confirm(`${item.skill} CV-ndən silinsin? Ballar yenidən hesablanacaq.`)) return;
    busy(remove, "Silinir…", async () => {
      const { rescored } = await api(`/learned-skills/${item.id}`, { method: "DELETE" });
      const { error } = await rescore(rescored);
      await loadCv();
      toast(error || "Silindi, ballar yeniləndi.");
    });
  };
  return el("p", { className: "small" }, `${item.line} `, remove);
}

$("cv-form").onsubmit = (event) => {
  event.preventDefault();
  busy(event.submitter, "Yüklənir və ballar hesablanır…", async () => {
    const form = new FormData();
    form.append("file", $("cv-file").files[0]);
    await api("/cv", { method: "POST", body: form });
    await api("/roles", { method: "POST" }).catch(() => null); // alınmasa, ilk axtarışda yenidən cəhd olunur
    const { errors } = await api("/process-new", { method: "POST" });
    event.target.reset();
    await loadCv();
    toast(errors[0] || "CV yükləndi, ballar yeniləndi.");
  });
};

$("profile-form").onsubmit = (event) => {
  event.preventDefault();
  busy(event.submitter, "Saxlanır…", async () => {
    await api("/profile", sendJson("PUT", { birth_year: Number($("birth-year").value) || null, level: $("my-level").value || null }));
    // Səviyyə boş saxlanıbsa, /process-new onu CV-dən tapır.
    const hasCv = await api("/cv").then(() => true, () => false);
    const { errors } = hasCv && !$("my-level").value ? await api("/process-new", { method: "POST" }) : { errors: [] };
    await loadCv();
    toast(errors[0] || "Saxlandı. Xəbərdarlıqlar “Vakansiyalar” bölməsindədir.");
  });
};

// ---------- Bölmələr ----------

const loaders = { vacancies: loadVacancies, skills: loadSkills, plan: loadPlan, applications: loadApplications, add: loadCv };

async function openTab(name) {
  for (const button of document.querySelectorAll("nav button")) {
    button.setAttribute("aria-selected", button.dataset.tab === name);
    $(`tab-${button.dataset.tab}`).hidden = button.dataset.tab !== name;
  }
  try {
    await loaders[name]?.();
  } catch (error) {
    toast(error.message);
  }
}

document.querySelector("nav").onclick = (event) => {
  if (event.target.dataset.tab) openTab(event.target.dataset.tab);
};
$("scope").onchange = $("fit").onchange = $("level-ok").onchange = $("age-ok").onchange = $("level").onchange = () => {
  renderList();
  renderDetail();
};
// ---------- İşıqlı və qaranlıq rejim ----------

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  $("theme").textContent = theme === "dark" ? "İşıqlı" : "Qaranlıq";
  $("theme").ariaLabel = `${$("theme").textContent} rejim`;
}
$("theme").onclick = () => {
  const theme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  localStorage.setItem("theme", theme);
  applyTheme(theme);
};
applyTheme(document.documentElement.dataset.theme);

// ---------- Hesab ----------

function showLogin(register = false) {
  $("auth").hidden = false;
  $("auth-title").textContent = register ? "Hesab yarat" : "Daxil ol";
  $("auth-lead").textContent = register
    ? "Öz CV-ni yüklə, vakansiyalar sənə görə qiymətləndirilsin. Parol ən azı 10 simvol olsun və başqa saytda işlətdiyin parol olmasın."
    : "CV-n, balların və müraciətlərin yalnız sənin hesabında görünür.";
  $("auth-submit").textContent = register ? "Hesab yarat" : "Daxil ol";
  $("auth-switch").textContent = register ? "Hesabım var, daxil olmaq istəyirəm" : "Hesabım yoxdur, yaratmaq istəyirəm";
  $("auth-password").autocomplete = register ? "new-password" : "current-password";
  $("auth-password").minLength = register ? 10 : 0;
  $("auth-error").hidden = true;
  $("auth-switch").onclick = () => showLogin(!register);
  $("auth-form").onsubmit = (event) => {
    event.preventDefault();
    $("auth-error").hidden = true;
    busy($("auth-submit"), "Yoxlanır…", async () => {
      try {
        const body = { username: $("auth-username").value, password: $("auth-password").value };
        const user = await api(register ? "/auth/register" : "/auth/login", sendJson("POST", body));
        $("auth-form").reset(); // parol səhifədə qalmasın
        $("auth-password").type = "password";
        await showPanel(user);
      } catch (error) {
        $("auth-error").textContent = error.message;
        $("auth-error").hidden = false;
      }
    });
  };
  $("auth-username").focus();
}

$("auth-show").onchange = (event) => ($("auth-password").type = event.target.checked ? "text" : "password");

async function showPanel(user) {
  state.user = user;
  $("auth").hidden = true;
  $("panel").hidden = $("logout").hidden = document.querySelector("nav").hidden = false;
  $("account-name").textContent = $("password-username").value = user.username;
  // Qadağanı API də yoxlayır, burada yalnız artıq düymə gizlədilir.
  $("delete-account").hidden = user.is_owner;
  const hasCv = await api("/cv").then(() => true, () => false);
  await openTab(hasCv ? "vacancies" : "add");
  if (!hasCv) toast("Əvvəl CV-ni yüklə, sonra vakansiyalar sənə görə qiymətləndiriləcək.");
}

// Səhifəni təzələyirik ki, əvvəlki istifadəçinin məlumatı yaddaşda qalmasın.
$("logout").onclick = () =>
  busy($("logout"), "Çıxılır…", async () => {
    await api("/auth/logout", { method: "POST" });
    location.reload();
  });

$("password-form").onsubmit = (event) => {
  event.preventDefault();
  busy(event.submitter, "Dəyişir…", async () => {
    await api("/auth/password", sendJson("PUT", { current: $("password-current").value, new: $("password-new").value }));
    event.target.reset();
    toast("Parol dəyişdi, başqa cihazlardakı girişlər bağlandı.");
  });
};

$("delete-form").onsubmit = (event) => {
  event.preventDefault();
  if (!confirm("Hesab və bütün məlumatın həmişəlik silinsin?")) return;
  busy(event.submitter, "Silinir…", async () => {
    await api("/auth/me", sendJson("DELETE", { password: $("delete-password").value }));
    location.reload();
  });
};

api("/auth/me").then(showPanel, () => showLogin());

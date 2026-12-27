// Раздел «Гемблинг»: страницы «Автовыпуск» и «Один шортс».
// Общие помощники программы: $, esc, api, S, refresh, keyGate, reveal, fileName, showPage.
(() => {
  let C = null, A = null, V = [], dirty = false;
  const F = ["brCh", "brTpl", "brTopic", "brKeys", "brSrc"];
  const st = document.createElement("style");
  st.textContent = `.br-row{display:flex;gap:10px;align-items:center;flex-wrap:wrap}.br-pill{padding:5px 12px;border-radius:99px;background:rgba(255,255,255,.07);font-size:13px}.br-ok{color:#5fe39a}.br-warn{color:#ffcf5a}
    .br-t{width:100%;border-collapse:collapse;font-size:13px}.br-t td{padding:5px 6px;border-top:1px solid var(--line);vertical-align:middle}.br-t input,.br-t select,.br-p input,.br-p select{width:100%;background:rgba(0,0,0,.35);color:inherit;border:1px solid var(--line);border-radius:8px;padding:6px 8px;font:inherit;color-scheme:dark}#baTok,#baLnk{flex:1;min-width:0;background:rgba(0,0,0,.35);color:inherit;border:1px solid var(--line);border-radius:10px;padding:10px 12px;font:inherit}.br-t option,.br-p option{background:#10201a;color:#fff}.br-t :disabled,.br-p :disabled{opacity:.6}.br-p{display:grid;grid-template-columns:190px minmax(0,1fr) 92px;gap:12px;align-items:center;padding:10px 0;border-top:1px solid var(--line);font-size:13px}.br-p .b{grid-column:2/-1;display:flex;gap:8px;flex-wrap:wrap;align-items:center}.br-p .b select{width:auto}.br-p .d{line-height:1.5;opacity:.85}.br-p .s{text-align:right}.br-p .k{display:grid;grid-template-columns:170px minmax(0,1fr);gap:8px;margin-top:6px}@media(max-width:900px){.br-p{grid-template-columns:1fr auto}.br-p .w,.br-p .b{grid-column:1/-1}.br-p .w{grid-row:2}}.br-t .d{white-space:nowrap;opacity:.75}`;
  document.head.append(st);

  $("pageBrauto").innerHTML = `
  <div class="phead"><div class="pi">🤖</div><div><h1>Автовыпуск · Гемблинг</h1><p>Новости программа находит и снимает сама. Постоянные темы идут по плану, который ты утверждаешь раз в три дня. Готовые ролики ложатся в папку, в Telegram приходят только уведомления</p></div></div>
  <div class="card">
    <div class="br-row"><label class="opt" style="display:inline-flex;margin:0"><input type="checkbox" class="cb" id="baOn"><span class="sw"></span> <b>Автовыпуск включён</b></label>
      <label class="opt" style="display:inline-flex;margin:0"><input type="checkbox" class="cb" id="baHot"><span class="sw"></span> Важные новости — сразу, вне расписания</label></div>
    <div id="baNeed" class="hint br-warn" style="margin-top:10px"></div>
    <div id="baNext" class="br-row" style="margin-top:12px"></div>
    <div class="br-row ba-el" style="margin-top:10px"></div>
    <div class="mfoot" style="margin-top:14px"><button class="btn primary" id="baRun">🎬 Сделать выпуск сейчас</button><span class="hint" id="baHint" style="margin-left:10px"></span></div>
  </div>
  <div class="sect"><h2>Telegram</h2></div>
  <div class="card" id="baTg"></div>
  <div class="sect"><h2>Google Таблица</h2></div>
  <div class="card" id="baSh"></div>
  <div class="sect"><h2>План постоянных тем</h2><div class="spacer"></div><button class="btn small danger" id="baClear">🗑 Очистить план</button> <button class="btn small" id="baDraft">📅 Составить на 3 дня</button> <button class="btn small primary" id="baOk">✅ Утвердить план</button></div>
  <div class="card"><div class="hint" id="baCap" style="margin-bottom:8px"></div><div id="baPlan"></div></div>
  <div class="sect"><h2>Готовые ролики за три дня</h2></div>
  <div class="card" id="baMadeC"><div class="hint" style="margin-bottom:8px">Ролик не понравился — нажми «🔁 Переснять» и выбери, что именно. План не сдвинется, а прежний ролик уйдёт в папку «Неудачные», как только будет готов новый.</div><div id="baMade"></div><div class="hint" id="baMH" style="margin-top:8px"></div></div>
  <div class="sect"><h2>Ключи</h2></div>
  <div class="card"><div class="hint" style="margin-bottom:8px">Программа берёт ключ отсюда, подбирает к нему шаблон и только потом тему. Если тему убрать, её ключ встаёт первым в очередь.</div><div id="baKeys"></div>
    <details style="margin-top:12px"><summary>Изменить список</summary><div class="hint" id="baKH" style="margin:8px 0"></div><textarea id="baKT" class="tc" rows="16" spellcheck="false" style="width:100%;font-family:monospace"></textarea><div style="margin-top:8px"><button class="btn small primary" id="baKS">Сохранить ключи</button></div></details></div>
  <div class="sect"><h2>Ближайшие новостные ролики</h2></div>
  <div class="card" id="baQ"></div>
  <div class="sect"><h2>Новости, которые видит программа</h2></div>
  <div class="card" id="baNews"></div>
  <details><summary class="sect" style="cursor:pointer"><h2>Каналы, голоса и время</h2></summary>
  <div class="card">
    <div class="egrid"><div class="field"><label>Дневной выпуск готов к (время Бразилиа)</label><input id="baDay" type="time"></div>
      <div class="field"><label>Вечерний выпуск готов к (время Бразилиа)</label><input id="baEve" type="time"></div></div>
    <div class="egrid"><div class="field"><label>Начинать заранее, минут</label><input id="baLead" type="number" min="20" max="240"></div>
      <div class="field"><label>Важных новостей вне расписания, не больше в день</label><input id="baMax" type="number" min="1" max="6"></div></div>
    <div class="egrid"><div class="field"><label>Проверять новости раз в … минут</label><input id="baRad" type="number" min="20" max="360" step="10"></div><div></div></div>
    <div id="brChs" style="margin-top:14px"></div>
    <div class="hint">Канал, у которого включены только новостные шаблоны («Срочно», «Цифра», «Карта», «Лента времени», «До и после»), считается новостным. Голоса мошенника и жертвы нужны для «Переписки», можно не выбирать. Цвета программа чередует сама.</div>
    <div class="field" style="margin-top:14px"><label>Куда складывать готовые ролики</label><div class="inline"><input id="brOut" type="text"><button class="btn small" data-pick="brOut">Выбрать…</button></div></div>
    <div class="egrid" style="margin-top:14px">
      <div class="field"><label>Папка с музыкой (пусто — своя мелодия программы)</label><div class="inline"><input id="brMusic" type="text"><button class="btn small" data-pick="brMusic">Выбрать…</button></div></div>
      <div class="field"><label>Папка с фоновыми видео (если нет ключа Pixabay)</label><div class="inline"><input id="brDir" type="text"><button class="btn small" data-pick="brDir">Выбрать…</button></div></div>
    </div>
    <div class="mfoot" style="margin-top:14px"><button class="btn small" id="brAdd">+ Канал</button> <button class="btn primary" id="brSave">Сохранить</button><span class="hint" id="brSaved" style="margin-left:10px"></span></div>
  </div></details>`;

  $("pageBrshort").innerHTML = `
  <div class="phead"><div class="pi">⚡</div><div><h1>Один шортс</h1><p>Если нужен ролик вне автовыпуска: канал, тема или ссылка на новость, и всё. Цвет, фон, музыку и субтитры программа выберет сама</p></div></div>
  <div class="card">
    <div class="egrid"><div class="field"><label>Канал</label><select id="brCh"></select></div><div class="field"><label>Шаблон</label><select id="brTpl"></select></div></div>
    <div class="field"><label>Тема ролика</label><input id="brTopic" type="text" placeholder="Например: почему сайт просит ещё один депозит перед выводом"></div>
    <div class="field"><label>Ключи (через запятую, главный — первым)</label><input id="brKeys" type="text" placeholder="casas de apostas, golpe do pix"></div>
    <div class="field"><label id="brSrcL">Новость: ссылка или текст статьи</label><textarea id="brSrc" class="tc" rows="3" placeholder="https://… или вставь текст. Факты берутся только отсюда"></textarea></div>
    <div class="field"><label>Что показать в ролике (необязательно)</label><textarea id="brWish" class="tc" rows="3" maxlength="600" placeholder="Своими словами, по-русски. Например: на фоне ночной стадион и телефон в руке, на превью два телефона, целый и разбитый"></textarea><div class="hint">Влияет только на картинку: фон, надписи на экране и превью. В описание и теги этот текст не попадает.</div></div>
    <div class="field"><label>Своё превью (необязательно)</label><div class="inline"><input id="brThumb" type="text" placeholder="Пусто — нарисует OpenAI"><button class="btn small" id="brThumbB">Выбрать…</button></div></div>
    <div class="hint">Превью всегда вшито последним кадром: при публикации выбери этот кадр как обложку.</div>
    <div class="hint" id="brTip" style="margin-top:6px"></div>
    <div class="br-row ba-el" style="margin-top:10px"></div>
    <div class="mfoot" style="margin-top:14px"><button class="btn primary" id="brGo">🎬 Сделать шортс</button><span class="hint" id="brHint" style="margin-left:10px"></span></div>
  </div>
    <div class="sect"><h2>Последние ролики</h2></div><div class="card" id="brLast"></div>`;

  let keysDirty = false, openR = "";
  const openT = new Set();        // у каких роликов раскрыт текст
  const textBtn = m => (m.lines || []).length ? `<button class="btn small" data-tx="${esc(m.id)}">${openT.has(m.id) ? "Скрыть текст" : "📄 Текст"}</button>` : "";
  const textBox = m => openT.has(m.id) && (m.lines || []).length ? `<div style="margin-top:8px;padding:10px 12px;border-radius:10px;background:rgba(0,0,0,.28);line-height:1.6;user-select:text">${m.lines.map(esc).join("<br>")}</div>` : "";
  function drawEleven() {
    const e = A.eleven || {}, low = e.left != null && e.left < Math.max(2000, e.limit * .1);
    const d = e.reset ? new Date(e.reset * 1000).toLocaleDateString("ru-RU", { day: "numeric", month: "long" }) : "";
    document.querySelectorAll(".ba-el").forEach(x => { x.innerHTML = e.left != null ? `<span class="br-pill">🎙 Озвучка ElevenLabs: осталось <b class="${low ? "br-warn" : "br-ok"}">${e.left.toLocaleString("ru-RU")}</b> из ${e.limit.toLocaleString("ru-RU")} кредитов${d ? ` · обновятся ${esc(d)}` : ""}</span>` : e.note ? `<span class="hint">🎙 ${esc(e.note)}</span>` : ""; });
  }
  const MODES = [["text", "✍️ Текст", "та же тема и тот же шаблон, ИИ напишет заново"], ["template", "🧩 Шаблон", "та же тема в другом шаблоне"], ["topic", "💡 Тема", "новая тема под тот же ключ"], ["bg", "🎞 Фон", "текст и озвучка останутся"], ["cover", "🖼 Превью", "текст, озвучка и фон останутся"]];
  function drawMade() {
    if (openR && $("baMade").querySelector(".ba-r")) return;      // не стираем то, что пишет человек
    $("baMade").innerHTML = A.made.length ? `<table class="br-t">${A.made.map(m => `<tr><td class="d">${esc(m.when)} ${esc(m.slot)}<br><b>${esc(m.channel)}</b></td><td>${m.file ? `<a href="#" data-f="${esc(m.file)}">${esc(m.title)}</a>` : esc(m.title)}<div class="hint">${esc(m.template)}${m.redo ? ` · переснят: ${m.redo}` : ""}</div>${textBox(m)}</td><td class="d" style="text-align:right">${textBtn(m)} <button class="btn small" data-re="${m.id}">${openR === m.id ? "Закрыть" : "🔁 Переснять"}</button></td></tr>` + (openR === m.id ? `<tr class="ba-r"><td colspan="3">
      <input id="baRN" type="text" maxlength="400" placeholder="Что не так? Необязательно, например: скучное начало" style="width:100%;margin-bottom:8px">
      ${MODES.map(([k, n, h]) => `<div style="margin:6px 0"><button class="btn small" data-rm="${k}" ${(k === "bg" || k === "cover") && !m.kit ? "disabled" : ""}>${k === "topic" && m.news ? "💡 Новость" : n}</button> <span class="hint">${k === "topic" && m.news ? "другая новость: первая из очереди или следующая по важности" : h}${(k === "bg" || k === "cover") && !m.kit ? " (недоступно: у этого ролика они не сохранены)" : ""}</span></div>`).join("")}
      <div class="hint">Если ролик уже на YouTube, удали его там или скрой, иначе на канале будет два похожих.</div></td></tr>` : "")).join("")}</table>` : `<div class="hint">Здесь появятся ролики, как только снимутся</div>`;
  }
  const openMade = id => { openR = openR === id ? "" : id; $("baMade").innerHTML = ""; drawMade(); };
  const toast2 = (id, t) => { const b = $(id), o = b.textContent; b.textContent = t; setTimeout(() => { b.textContent = o; }, 1500); };
  const post = (o) => api("/api/br/auto", o);
  const fail = r => { if (!r.error) return false; if (r.need_key) keyGate([r.need_key], ""); else alert(r.error); return true; };
  const busy = () => S.running && (alert("Дождись окончания текущей обработки"), true);
  function follow(hint, done) {
    refresh();
    const t = setInterval(async () => {
      const s = await api("/api/state"); if (s.running) { $(hint).textContent = s.message || "Работаю…"; return; }
      clearInterval(t); $(hint).textContent = s.error ? "⚠ " + s.error : (s.message || ""); await load(); done && done(s);
    }, 2000);
  }

  // ---------- автовыпуск
  const places = x => A.plan.filter(y => y.channel === x.channel && y.id !== x.id && !y.status && y.open).map(y => `<option value="${y.date}|${y.slot}">${esc(y.when)} ${y.slot === "day" ? "☀️ день" : "🌙 вечер"}</option>`).join("");
  const act = async o => { const r = await post(o); dirty = false; if (!fail(r)) { A = r; drawAuto(); } else loadAuto(); };
  function drawAuto() {
    const c = A.cfg;
    drawEleven();
    $("baOn").checked = c.enabled; $("baHot").checked = c.breaking; $("baDay").value = c.day; $("baEve").value = c.evening; $("baLead").value = c.lead; $("baMax").value = c.breaking_max; $("baRad").value = c.radar;
    $("baNeed").innerHTML = A.need.length ? "Чтобы заработало, добавь: " + A.need.map(esc).join(", ") + ". Ключи — в ⚙ Настройках, голоса — внизу страницы" : "";
    $("baNext").innerHTML = A.next.map(n => `<span class="br-pill">${esc(n.day)}, ${esc(n.slot)} выпуск: готов к <b>${esc(n.local)}</b> (${esc(n.ready)} в Бразилиа)${n.done ? ` · <span class="br-ok">сделано ${n.done}</span>` : ""}</span>`).join("");
    $("baTg").innerHTML = A.tg === "ok" ? `<div class="br-row"><span class="br-ok">✓ Подключён бот @${esc(c.tg_name)}</span><button class="btn small" data-a="test">Проверить</button><button class="btn small danger" data-a="off">Отключить</button></div>`
      : A.tg === "wait" ? `<div class="br-row"><span>Остался один шаг: открой <a href="${esc(A.tg_link)}" target="_blank">${esc(A.tg_link)}</a> на телефоне или здесь и нажми «Запустить»</span><button class="btn small danger" data-a="off">Отменить</button></div>${A.tg_note ? `<div class="hint br-warn">${esc(A.tg_note)}</div>` : ""}`
      : `<div class="hint" style="margin-bottom:8px">В Telegram открой @BotFather → /newbot → придумай имя. Скопируй токен, который он пришлёт, и вставь сюда. Бот нужен отдельный, не тот, что работает в Make.</div>
         <div class="inline"><input id="baTok" type="password" placeholder="Токен бота" autocomplete="off"><button class="btn small primary" data-a="connect">Подключить</button></div>`;
    $("baSh").innerHTML = A.sheet ? `<div class="br-row"><span class="${A.sheet_note ? "br-warn" : "br-ok"}">${A.sheet_note ? "⚠ " + esc(A.sheet_note) : "✓ План и готовые ролики заносятся сами"}</span>${A.sheet_url ? `<a class="btn small primary" href="${esc(A.sheet_url)}" target="_blank" rel="noreferrer">Открыть таблицу</a>` : ""}<button class="btn small danger" data-a="shoff">Отключить</button></div><div class="hint" style="margin-top:8px">Темы, заголовки, ключи и статус можно менять прямо в таблице: программа подхватит за пять минут.</div>`
      : `<div class="hint" style="margin-bottom:8px">В таблице открой меню «Контент-ферма» → «Строка подключения», скопируй её и вставь сюда</div><div class="inline"><input id="baLnk" type="password" placeholder="Строка подключения" autocomplete="off"><button class="btn small primary" data-a="shon">Подключить</button></div>`;
    if (!dirty) {
      const w = A.plan.filter(x => !x.ok && !x.status && !x.off).length;
      $("baOk").disabled = !w; $("baOk").textContent = w ? `✅ Утвердить план (${w})` : "✅ План утверждён";
      if (!A.plan.length) $("baOk").textContent = "✅ Утвердить план";
      $("baCap").textContent = A.plan.length ? `Тем впереди: ${A.used} из ${A.cap}, это 3 дня. Снятые ролики видны здесь до конца дня, потом остаются в «Готовых». Больше трёх дней не добавится: чтобы вписать свою, убери лишнюю или впиши поверх неё. Ролики по новостям идут сверх этого, их программа выбирает сама.` : "";
      const dis = x => x.status ? "disabled" : "";
      $("baPlan").innerHTML = A.plan.length ? A.plan.map(x => `<div class="br-p" data-id="${x.id}">
        <div class="d">${esc(x.when)} ${x.slot === "day" ? "☀️ день" : "🌙 вечер"}<br><b>${esc(x.channel)}</b></div>
        <div class="w"><input data-k="topic" type="text" placeholder="Свободно: впиши свою тему или программа подберёт сама перед выпуском" title="${esc(x.topic)}" value="${esc(x.topic)}" ${dis(x)}>
          <input data-k="title" type="text" style="margin-top:6px" placeholder="Заголовок на португальском (пусто — придумает ИИ)" value="${esc(x.title || "")}" ${dis(x)}>
          <div class="k"><select data-k="template" ${dis(x)}>${A.static_templates.map(t => `<option value="${t.id}" ${t.id === x.template ? "selected" : ""}>${esc(t.name)}</option>`).join("")}</select><input data-k="keys" type="text" value="${esc(x.keys)}" ${dis(x)}></div></div>
        <div class="s">${x.status ? `<span class="br-ok">${esc(x.status)}</span>` : x.off ? `<span class="br-warn">отменён</span>` : x.ok ? `<span class="br-ok">утверждено</span>` : `<span style="opacity:.7">черновик</span>`}</div>
        ${x.status ? `<div class="b">${x.file ? `<button class="btn small" data-f="${esc(x.file)}">📂 Показать ролик</button>` : ""}${textBtn(x)}</div>${openT.has(x.id) ? `<div class="b" style="display:block">${textBox(x)}</div>` : ""}` : `<div class="b">${x.off ? `<button class="btn small" data-back="${x.id}">↩ Вернуть</button>` : `<button class="btn small" data-redo="${x.id}">${x.topic ? "🔄 Другая тема" : "✨ Подобрать тему"}</button>${x.open ? `<select data-mv="${x.id}"><option value="">📅 Перенести…</option>${places(x)}</select>` : ""}${x.topic ? `<button class="btn small danger" data-cut="${x.id}">✖ Убрать</button>` : ""}`}</div>`}</div>`).join("")
        : `<div class="hint">Плана ещё нет. Нажми «Составить на 3 дня»: темы появятся здесь и придут в Telegram с кнопкой «Утвердить». Дальше программа сама предложит следующий план, когда этот будет заканчиваться.</div>`;
    }
    const K = { oficial: "факт", declaracao: "заявление", rumor: "слух" };
    $("baQ").innerHTML = `<div class="hint" style="margin-bottom:8px">Ничего не трогать — программа выберет сама, её выбор может смениться, если появится новость важнее. Чтобы поставить свою новость, нажми «➕ В очередь» в списке ниже. В день выходит не больше трёх новостных роликов: днём один, остальные вечером.</div>` + (A.lineup.length ? `<table class="br-t">${A.lineup.map((x, i) => `<tr><td class="d">${esc(x.when)} ${x.slot === "day" ? "☀️ день" : "🌙 вечер"}</td>
      <td>${x.id ? `<a href="${esc(x.link)}" target="_blank" rel="noreferrer">${esc(x.ru)}</a>` : `<span style="opacity:.6">подходящей новости пока нет, программа ищет</span>`}</td>
      <td class="d">${!x.id ? "" : x.mine ? `<span class="br-ok">📌 поставили вы</span>` : `🤖 выбор программы`}</td>
      <td class="d" style="text-align:right">${x.mine && i ? `<button class="btn small" data-nup="${esc(x.id)}" title="Раньше">▲</button> ` : ""}${x.id && !x.mine ? `<button class="btn small" data-nadd="${esc(x.id)}">📌 Закрепить</button> ` : ""}${x.id ? `<button class="btn small danger" data-ndel="${esc(x.id)}">✖ Убрать</button>` : ""}</td></tr>`).join("")}</table>` : `<div class="hint">Нет канала, который ведёт новости</div>`);
    drawMade();
    $("baKeys").innerHTML = `<table class="br-t">${A.keys.map(k => `<tr><td>${esc(k.key)}</td><td class="d">${k.vol} тыс. в месяц</td><td class="d">${esc(k.group)}</td><td class="d">${k.n ? `роликов: ${k.n}, последний ${k.last.slice(8)}.${k.last.slice(5, 7)}` : `<span class="br-warn">ещё не использован</span>`}</td><td class="d">${k.wait ? `<span class="br-ok">первый в очереди</span>` : k.plan ? `в плане: ${k.plan}` : ""}</td></tr>`).join("")}</table>`;
    $("baKH").textContent = `Одна строка — один ключ: ключ; тысяч запросов в месяц; группа. Группы: ${A.groups.join(", ")}. Можно две группы через запятую.`;
    if (!keysDirty && document.activeElement !== $("baKT")) $("baKT").value = A.keys_text;
    $("baNews").innerHTML = (A.news_note ? `<div class="hint br-warn" style="margin-bottom:8px">⚠ ${esc(A.news_note)}</div>` : "") + (A.news.length ? `<table class="br-t">${A.news.map(n => `<tr><td class="d"><b class="${n.imp >= 8 ? "br-warn" : ""}">${n.imp == null ? "…" : n.imp}</b></td><td><a href="${esc(n.link)}" target="_blank" rel="noreferrer">${esc(n.ru || n.title)}</a></td>
      <td class="d">${esc(n.source)}</td><td class="d">${esc(K[n.kind] || "")}</td><td class="d">${n.age < 1 ? "только что" : n.age + " ч назад"}</td><td class="d">${n.used ? `<span class="br-ok">ролик сделан</span>` : n.person ? `<span class="br-warn">пропуск: обвинение</span>` : A.queue.includes(n.id) ? `<span class="br-ok">📌 в очереди</span>` : `<button class="btn small" data-nadd="${esc(n.id)}">➕ В очередь</button>${n.skip ? " <span style='opacity:.6'>вы убрали</span>" : ""}`}</td></tr>`).join("")}</table><div class="hint" style="margin-top:8px">Цифра слева — важность от 0 до 10. От 8 — ролик сразу, от 5 — в ближайший выпуск. Новости с обвинениями против известных людей программа пропускает.</div>`
      : `<div class="hint">Появятся после включения автовыпуска: программа проверяет сайты раз в час</div>`);
  }
  const rows = () => [...document.querySelectorAll("#baPlan [data-id]")].map(r => { const o = { id: r.dataset.id }; r.querySelectorAll("[data-k]").forEach(x => o[x.dataset.k] = x.value.trim()); return o; });
  const setA = async o => { const r = await post({ action: "set", ...o }); if (!fail(r)) { A = r; drawAuto(); } else loadAuto(); };
  async function loadAuto() { A = await api("/api/br/auto"); drawAuto(); }
  $("baOn").onchange = e => setA({ enabled: e.target.checked }); $("baHot").onchange = e => setA({ breaking: e.target.checked });
  $("baPlan").addEventListener("input", e => { if (!e.target.dataset.mv) dirty = true; });
  $("baPlan").addEventListener("change", async e => { const mv = e.target.dataset.mv; if (mv) { const [date, slot] = e.target.value.split("|"); if (slot) await act({ action: "move", id: mv, date, slot }); return; }
     const r = await post({ action: "edit", items: rows() }); dirty = false; if (!fail(r)) { A = r; drawAuto(); } });
  $("baOk").onclick = async () => { const r = await post({ action: "approve", items: rows() }); dirty = false; if (!fail(r)) { A = r; drawAuto(); } };
  $("baClear").onclick = async () => { if (busy() || !confirm("Убрать все неснятые темы и старый запас? Готовые ролики и новости останутся, ключи вернутся в очередь.")) return; await act({ action: "clear" }); };
  $("baKS").onclick = async () => { const r = await post({ action: "keys", text: $("baKT").value }); if (!fail(r)) { A = r; keysDirty = false; drawAuto(); toast2("baKS", "Сохранено ✓"); } };
  $("baKT").addEventListener("input", () => { keysDirty = true; });
  $("baDraft").onclick = async () => { if (busy()) return; const r = await post({ action: "draft" }); if (!fail(r)) follow("baHint"); };
  $("baRun").onclick = async () => { if (busy()) return; const r = await post({ action: "run" }); if (!fail(r)) follow("baHint"); };
  $("pageBrauto").addEventListener("click", async e => {
    const d = e.target.dataset || {};
    if (d.a === "connect") { const r = await post({ action: "connect", token: $("baTok").value }); if (!fail(r)) { A = r; drawAuto(); } }
    else if (d.a === "off") { if (confirm("Отключить Telegram?")) { A = await post({ action: "connect", token: "" }); drawAuto(); } }
    else if (d.a === "shon") { e.target.disabled = true; const r = await post({ action: "sheet", link: $("baLnk").value }); e.target.disabled = false; if (!fail(r)) { A = r; drawAuto(); } }
    else if (d.a === "shoff") { if (confirm("Отключить таблицу? Сама таблица останется")) { A = await post({ action: "sheet", link: "" }); drawAuto(); } }
    else if (d.a === "test") { const r = await post({ action: "test" }); fail(r); }
    else if (d.tx) { openT.has(d.tx) ? openT.delete(d.tx) : openT.add(d.tx); const n = ($("baRN") || {}).value; $("baMade").innerHTML = ""; const o = dirty; dirty = false; const L = o ? rows() : []; if (o) { const r = await post({ action: "edit", items: L }); if (!fail(r)) A = r; } drawAuto(); if (n && $("baRN")) $("baRN").value = n; }
    else if (d.re) openMade(d.re);
    else if (d.f) { e.preventDefault(); reveal(d.f); }
    else if (d.rm) { if (busy()) return; const r = await post({ action: "retake", id: openR, mode: d.rm, note: $("baRN").value }); if (!fail(r)) { openMade(openR); follow("baMH"); } }
    else if (d.nadd) await act({ action: "news_add", id: d.nadd });
    else if (d.ndel) await act({ action: "news_del", id: d.ndel });
    else if (d.nup) await act({ action: "news_up", id: d.nup });
    else if (d.cut) { if (confirm("Убрать эту тему? Следующие темы канала сдвинутся на одно место вперёд, последнее место освободится: туда можно вписать свою тему.")) await act({ action: "cancel", id: d.cut }); }
    else if (d.back) await act({ action: "restore", id: d.back });
    else if (d.redo) { if (busy()) return; const r = await post({ action: "redo", ids: [d.redo] }); if (!fail(r)) follow("baHint"); }
    else if (d.pick) { const r = await api("/api/pick", { kind: "folder" }); if (r.path) { $(d.pick).value = r.path; save(); } }
    else if (d.del !== undefined) { C.channels = read(); C.channels.splice(+d.del, 1); drawCh(); }
  });
  setInterval(() => { if (!dirty && $("pageBrauto").classList.contains("on") && !(document.activeElement && document.activeElement.closest && document.activeElement.closest("#pageBrauto input, #pageBrauto select"))) loadAuto(); }, 8000);

  // ---------- каналы
  const vsel = (k, v, ph) => `<select data-k="${k}"><option value="">${ph}</option>${v && !V.some(x => x.id === v) ? `<option value="${esc(v)}" selected>${esc(v)}</option>` : ""}${V.map(x => `<option value="${esc(x.id)}" ${x.id === v ? "selected" : ""}>${esc(x.name)}${x.desc ? " · " + esc(x.desc) : ""}</option>`).join("")}</select>`;
  function drawCh() {
    $("brChs").innerHTML = C.channels.map((c, i) => `<div data-i="${i}" style="border-top:1px solid var(--line);padding:14px 0">
      <div class="egrid"><div class="field"><label>Канал (бейдж в ролике)</label><input data-k="name" type="text" value="${esc(c.name)}"></div>
        <div class="field"><label>Голос канала</label>${vsel("voice", c.voice, "Выбери голос")}</div></div>
      <div class="egrid"><div class="field"><label>Голоса «Переписки»: мошенник и жертва</label><div class="inline">${vsel("voice2", c.voice2, "как у канала")}${vsel("voice3", c.voice3, "как у канала")}</div></div>
        <div class="field"><label>Цвета</label><div class="inline"><input data-k="colors" type="text" value="${esc(c.colors.join(", "))}">${c.colors.map(x => `<i style="width:22px;height:22px;border-radius:6px;flex:none;background:${esc(x)}"></i>`).join("")}</div></div></div>
      <div class="br-row">${C.all_templates.map(t => `<label class="opt" style="display:inline-flex;margin:0;font-size:13px"><input type="checkbox" class="cb" data-t="${t.id}" ${c.templates.includes(t.id) ? "checked" : ""}><span class="sw"></span> ${esc(t.name)}</label>`).join("")}
        <button class="btn small danger" data-del="${i}">Убрать канал</button></div></div>`).join("");
  }
  const read = () => [...document.querySelectorAll("#brChs [data-i]")].map(d => {
    const o = { templates: [...d.querySelectorAll("[data-t]")].filter(x => x.checked).map(x => x.dataset.t) };
    d.querySelectorAll("[data-k]").forEach(x => o[x.dataset.k] = x.dataset.k === "colors" ? x.value.split(/[,\s]+/).filter(Boolean).map(s => s[0] === "#" ? s : "#" + s) : x.value.trim());
    return o;
  });
  async function save() {
    C = await api("/api/br/config", { channels: read(), music: $("brMusic").value, footage_dir: $("brDir").value, out_dir: $("brOut").value.trim() }); drawAll();
    const r = await post({ action: "set", day: $("baDay").value, evening: $("baEve").value, lead: $("baLead").value, breaking_max: $("baMax").value, radar: $("baRad").value });
    if (!fail(r)) { A = r; drawAuto(); $("brSaved").textContent = "✓ Сохранено"; setTimeout(() => $("brSaved").textContent = "", 2500); }
  }
  $("brSave").onclick = save;
  $("brAdd").onclick = () => { C.channels = read(); C.channels.push({ name: "Новый канал", colors: ["#FF7A6E"], voice: "", voice2: "", voice3: "", templates: C.all_templates.filter(t => !t.need_source).map(t => t.id) }); drawCh(); };

  // ---------- один шортс
  const ch = () => C.channels.find(c => c.name === $("brCh").value) || C.channels[0];
  function tip() {
    const t = C.all_templates.find(x => x.id === $("brTpl").value), my = C.all_templates.filter(x => (ch()?.templates || []).includes(x.id));
    const need = t ? t.need_source : my.length && my.every(x => x.need_source);
    $("brSrcL").textContent = "Новость: ссылка или текст статьи" + (need ? "" : " (необязательно)");
    $("brTip").textContent = t ? `${t.name}: ${t.hint}${t.need_source ? ". Нужна новость, чтобы даты и цифры были настоящими" : ""}` : `По очереди: ${my.map(x => x.name).join(", ")}`;
  }
  function drawAll() {
    const v = $("brCh").value, tv = $("brTpl").value;
    $("brCh").innerHTML = C.channels.map(c => `<option>${esc(c.name)}</option>`).join(""); if (v) $("brCh").value = v; if (!$("brCh").value && C.channels[0]) $("brCh").value = C.channels[0].name;
    $("brTpl").innerHTML = `<option value="">Чередовать шаблоны канала</option>` + C.all_templates.map(t => `<option value="${t.id}">${esc(t.name)} · ${esc(t.hint)}</option>`).join(""); $("brTpl").value = tv || "";
    $("brMusic").value = C.music; $("brDir").value = C.footage_dir; $("brOut").value = C.out_dir; $("brOut").placeholder = C.out_now;
    $("brLast").innerHTML = (C.recent || []).map(r => `<div class="hint" style="padding:5px 0">${esc(r.date)} · ${esc(r.channel)} · ${esc(r.template)} · <a href="#" data-f="${esc(r.file)}">${esc(fileName(r.file))}</a></div>`).join("") || `<div class="hint">Здесь появятся готовые ролики</div>`;
    drawCh(); tip();
  }
  async function load() { C = await api("/api/br/config"); drawAll(); await loadAuto(); }
  F.forEach(k => $(k).addEventListener("change", () => { const o = {}; F.forEach(q => o[q] = $(q).value); try { localStorage.setItem("cf_br", JSON.stringify(o)); } catch (e) {} tip(); }));
  $("pageBrshort").addEventListener("click", e => { const f = (e.target.dataset || {}).f; if (f) { e.preventDefault(); reveal(f); } });
  $("brThumbB").onclick = async () => { const r = await api("/api/pick", { kind: "image" }); if (r.path) $("brThumb").value = r.path; };
  $("brGo").onclick = async () => {
    if (busy() || !await keyGate(["api_key"], "Шортсы") || !await keyGate(["eleven_key"], "Шортсы")) return;
    const r = await api("/api/br/make", { channel: $("brCh").value, template: $("brTpl").value, topic: $("brTopic").value.trim(), keys: $("brKeys").value.trim(), source: $("brSrc").value.trim(), thumb: $("brThumb").value.trim(), wish: $("brWish").value.trim() });
    if (fail(r)) return;
    $("brGo").disabled = true;
    follow("brHint", s => { $("brGo").disabled = false; const d = s.result && s.result.kind === "brshort" && s.result.data; if (d) { $("brHint").innerHTML = `✓ ${esc(d.template)} · ${Math.round(d.duration)} с · <a href="#" data-f="${esc(d.file)}">показать в папке</a>`; if (d.cover_note) $("brHint").innerHTML += `<br><span class="br-warn">Превью простое: ${esc(d.cover_note)}</span>`; $("brThumb").value = ""; $("brWish").value = ""; } });
  };

  // голоса по умолчанию: ищем в аккаунте ElevenLabs по имени; то, что выбрано вручную, не трогаем
  async function defVoices() {
    const nm = x => x.name.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase(), by = r => (V.find(x => r.test(nm(x))) || {}).id || "";
    const mine = x => /твой голос/.test(x.desc || ""), fem = x => /\bfemale\b|женск/i.test(x.desc || "");
    const marcio = by(/\bmarcio\b/), mario = by(/\bmario\b/), her = (V.find(x => mine(x) && fem(x)) || V.find(fem) || {}).id || "";
    const D = { "Apostas no Brasil Notícias": [mario || marcio, "", ""], "Casas de Apostas: Alerta": [marcio || mario, mario, her], "Cassino Sem Segredo": [her || mario, "", ""] };
    let n = 0;
    C.channels.forEach(c => { const d = D[c.name]; if (!d || c.voice) return; ["voice", "voice2", "voice3"].forEach((k, i) => { if (!c[k] && d[i] && d[i] !== (i ? c.voice : "")) { c[k] = d[i]; n++; } }); });
    if (n) { C = await api("/api/br/config", { channels: C.channels }); drawAll(); }
  }
  (async () => {
    try { V = (await api("/api/eleven_voices")).voices || []; } catch (e) {}
    await load(); await defVoices(); await loadAuto();
    try { const o = JSON.parse(localStorage.getItem("cf_br") || "{}"); F.forEach(k => { if (o[k]) $(k).value = o[k]; }); } catch (e) {}
    if (!$("brCh").value && C.channels[0]) $("brCh").value = C.channels[0].name; tip();
  })();
})();

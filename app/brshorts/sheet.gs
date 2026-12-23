/** @OnlyCurrentDoc */
// Контент-ферма → Google Таблица: план и готовые ролики раздела «Ставки · Бразилия».
// Доступ к этой таблице есть только у того, кто знает ключ подключения (меню «Контент-ферма»).
var URL_EXEC = '';
var NAME = 'План шортсов';
var HEAD = ['Дата', 'Выпуск', 'Канал', 'Шаблон', 'Тема', 'Заголовок ролика', 'Ключи', 'Запросов в месяц', 'Статус', 'Источник новости', 'ID'];
var F = ['date', 'slot', 'channel', 'template', 'topic', 'title', 'keys', 'volume', 'status', 'link', 'id'];
var ST = ['черновик', 'утверждён', 'готов', 'опубликован', 'пропущен'];

function onOpen() {
  SpreadsheetApp.getUi().createMenu('Контент-ферма').addItem('Строка подключения', 'showKey').addItem('Новый ключ (старый перестанет работать)', 'newKey').addToUi();
  sheet_();
}
function key_() {
  var p = PropertiesService.getScriptProperties(), k = p.getProperty('key');
  if (!k) { k = Utilities.getUuid().replace(/-/g, ''); p.setProperty('key', k); }
  return k;
}
function showKey() {
  var s = (URL_EXEC || 'АДРЕС_ВЕБ_ПРИЛОЖЕНИЯ') + '#' + key_();
  SpreadsheetApp.getUi().showModalDialog(HtmlService.createHtmlOutput('<p style="font:14px sans-serif">Скопируйте строку целиком и вставьте в программе: Ставки · Бразилия → Автовыпуск → Google Таблица</p><textarea style="width:100%;height:90px" onclick="this.select()" readonly>' + s + '</textarea>').setWidth(520).setHeight(210), 'Строка подключения');
}
function newKey() { PropertiesService.getScriptProperties().deleteProperty('key'); showKey(); }

function sheet_() {
  var ss = SpreadsheetApp.getActive(), sh = ss.getSheetByName(NAME);
  if (sh) return sh;
  sh = ss.insertSheet(NAME, 0);
  var n = HEAD.length;
  sh.getRange(1, 1, 1, n).setValues([HEAD]).setFontWeight('bold').setBackground('#17352a').setFontColor('#ffffff').setVerticalAlignment('middle');
  sh.setFrozenRows(1); sh.setRowHeight(1, 34);
  [95, 85, 190, 130, 330, 330, 300, 230, 105, 220, 60].forEach(function (w, i) { sh.setColumnWidth(i + 1, w); });
  sh.getRange('A2:A').setNumberFormat('ddd dd.MM').setHorizontalAlignment('center');
  sh.getRange('B2:K').setNumberFormat('@').setWrap(true); sh.getRange('A2:K').setVerticalAlignment('middle');
  sh.getRange('I2:I').setDataValidation(SpreadsheetApp.newDataValidation().requireValueInList(ST, true).setAllowInvalid(false).build());
  var r = sh.getRange('I2:I'), c = { 'черновик': '#fff3cd', 'утверждён': '#cfe8ff', 'готов': '#d4f2dc', 'опубликован': '#8fd6a5', 'пропущен': '#e6e6e6' };
  sh.setConditionalFormatRules(ST.map(function (s) { return SpreadsheetApp.newConditionalFormatRule().whenTextEqualTo(s).setBackground(c[s]).setRanges([r]).build(); }));
  sh.getRange(1, 1, sh.getMaxRows(), n).createFilter();
  sh.hideColumns(n);
  return sh;
}
function out_(o) { return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON); }
function doGet() { return out_({ ok: true }); }
function doPost(e) {
  var q;
  try { q = JSON.parse(e.postData.contents); } catch (x) { return out_({ error: 'bad json' }); }
  if (!q.key || q.key !== key_()) return out_({ error: 'key' });
  var lock = LockService.getScriptLock(); lock.waitLock(25000);
  try {
    var sh = sheet_(), n = HEAD.length, last = sh.getLastRow(), V = last > 1 ? sh.getRange(2, 1, last - 1, n).getValues() : [];
    if (q.op === 'write') {
      var at = {}, add = [];
      V.forEach(function (r, i) { if (r[n - 1]) at[r[n - 1]] = i; });
      (q.rows || []).slice(0, 500).forEach(function (o) {
        var r = F.map(function (f) {
          var v = o[f] == null ? '' : String(o[f]).slice(0, 1000);
          if (f === 'date') { var d = v.split('-'); return new Date(+d[0], +d[1] - 1, +d[2]); }
          return /^[=+\-@]/.test(v) ? "'" + v : v;
        });
        if (o.id in at) sh.getRange(at[o.id] + 2, 1, 1, n).setValues([r]); else add.push(r);
      });
      if (add.length) sh.getRange(last + 1, 1, add.length, n).setValues(add);
      if (sh.getLastRow() > 2) sh.getRange(2, 1, sh.getLastRow() - 1, n).sort([{ column: 1, ascending: true }, { column: 2, ascending: true }, { column: 3, ascending: true }]);
      return out_({ ok: true, added: add.length });
    }
    return out_({ ok: true, url: SpreadsheetApp.getActive().getUrl(), rows: V.filter(function (r) { return r[n - 1]; }).map(function (r) {
      var o = {}; F.forEach(function (f, i) { if (f !== 'date') o[f] = String(r[i]); }); return o; }) });
  } finally { lock.releaseLock(); }
}

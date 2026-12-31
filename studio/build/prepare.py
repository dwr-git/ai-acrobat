#!/usr/bin/env python3
"""Готовит исходный проект (PdfCraft) к сборке AI PDF. Запускается перед trunk (packaging/web/package.sh).

Исходный код в репозитории лежит БЕЗ наших правок — ровно как в storytold/pdfcraft (ревизия в
studio/UPSTREAM). Всё, чем AI PDF отличается внутри редактора, — точечные замены ниже; они делаются в
рабочей копии на машине сборки. Обновление на свежий исходный проект: заменить дерево исходников, оставить
studio/, apps/pdfcraft-web-boot/ и .github/, запустить сборку. Если исходный проект изменил место,
которое мы правим, сборка остановится здесь и назовёт его.

Переводы интерфейса исходный проект берёт из отдельного хранилища (storytold/craft-i18n, ревизия в
craft-i18n.rev); его копия передаётся переменной CRAFT_I18N_DIR — в ней меняется название программы и
добавляются наши строки перевода (studio/i18n/ru.tsv).

Мост страницы не нужен: свежий исходный проект сам даёт странице window.pdfcraft (команды) и режим
«хозяина» (data-host="page" на холсте) — ими пользуется studio.js.

Повторный запуск ничего не портит: сделанная замена распознаётся и пропускается.
"""
import os
import pathlib
import shutil
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
NAME = 'AI PDF'
UPSTREAM_NAME = 'PdfCraft'
# Адрес-метка: по нему страница (studio/web/studio.js) узнаёт «Все приложения» и уходит на homeUrl.
HOME_MARK = 'https://studio.invalid/home'
done = []


def stop(path, what, detail):
    sys.exit(f'prepare.py: {path}: «{what}» — {detail}. Исходный проект изменил это место: поправьте studio/build/prepare.py.')


def edit(path, old, new, what, count=1):
    p = ROOT / path
    s = p.read_text(encoding='utf-8')
    grows = old in new  # замена дописывает к старому тексту: сделана, если новый текст уже есть
    if (new in s) if grows else (old not in s and (not new or new in s)):
        done.append(f'= {what}')
        return
    if s.count(old) != count:
        stop(path, what, f'ожидалось {count} вхождений, найдено {s.count(old)}')
    p.write_text(s.replace(old, new), encoding='utf-8')
    done.append(f'+ {what}')



U = 'crates/ui-egui/src/'

# 1. Русский интерфейс, пока язык не выбран в настройках.
edit(U + 'i18n.rs', 'Lang::from_code(pref).unwrap_or_else(system_lang)', 'Lang::from_code(pref).or_else(|| Lang::from_code("ru")).unwrap_or_else(system_lang)',
     'русский по умолчанию')

# 1a. Интерфейс для страницы (window.pdfcraft), по которому работает помощник, — всегда, а не только с ?control в адресе.
edit('apps/pdfcraft-web/src/main.rs', 'if query_param("control").is_some() {', 'if true {', 'интерфейс для страницы включён')

# 1b. Текст страниц открытого документа для помощника: метод ui.text {from?, to?, max_chars?}.
edit(U + 'control/requests.rs', '        "ui.commands" => Ok(app.commands()),\n', '        "ui.commands" => Ok(app.commands()),\n        "ui.text" => app.page_text(p),\n', 'текст страниц для помощника: метод')
edit(U + 'control/host.rs', '    pub(crate) fn state(&self, ctx: &egui::Context) -> Value {\n', '''    /// AI PDF: the reading-order text of the active document's pages `from`..=`to` (1-based; default the current
    /// page), at most 30 pages and `max_chars` characters. Pages without a text layer (scans) come back empty.
    pub(crate) fn page_text(&self, p: &Value) -> Result<Value, String> {
        const MAX_PAGES: usize = 30;
        let view = self.active.and_then(|i| self.views.get(i)).ok_or("no document is open")?;
        let doc = self.session.get(view.id).ok_or("no document is open")?;
        let count = doc.info.pages.len();
        if count == 0 {
            return Ok(json!({ "name": doc.name, "pages": 0, "text": [] }));
        }
        let number = |k: &str| p.get(k).and_then(Value::as_u64).map(|n| usize::try_from(n).unwrap_or(usize::MAX));
        let from = number("from").unwrap_or(view.current().saturating_add(1)).clamp(1, count);
        let last = number("to").unwrap_or(from).clamp(from, count);
        let to = last.min(from.saturating_add(MAX_PAGES - 1));
        let max_chars = number("max_chars").unwrap_or(40_000).clamp(100, 200_000);
        let mut exporter = pdfcraft_engine::export::Exporter::new(doc);
        let (mut used, mut truncated, mut pages) = (0_usize, false, Vec::new());
        for page in from..=to {
            let mut text = exporter.text(page - 1).unwrap_or_default().trim_end().to_string();
            let room = max_chars.saturating_sub(used);
            if text.chars().count() > room {
                text = text.chars().take(room).collect();
                truncated = true;
            }
            used += text.chars().count();
            pages.push(json!({ "page": page, "text": text }));
            if truncated {
                break;
            }
        }
        Ok(json!({ "name": doc.name, "pages": count, "from": from, "to": to, "text": pages, "truncated": truncated || to < last }))
    }

    pub(crate) fn state(&self, ctx: &egui::Context) -> Value {
''', 'текст страниц для помощника')

# 2. Знаки ArtCraft исходного проекта — товарные знаки; изменённым версиям их лицензия велит их убрать.
#    В репозитории их нет; на их месте при сборке — наш знак (studio/web/mark.svg).
brand = ROOT / 'docs/brand'
brand.mkdir(parents=True, exist_ok=True)
for f in ('artcraft-mark.svg', 'artcraft-logo.svg', 'artcraft-logo-white.svg'):
    shutil.copyfile(ROOT / 'studio/web/mark.svg', brand / f)
done.append('+ наш знак вместо знаков ArtCraft')

# 2a. Наружу программа не ссылается: ссылка на сообщество ведёт на «Все приложения».
edit('crates/engine/src/links.rs', 'pub const DISCORD: &str = "https://discord.gg/artcraft";', f'pub const DISCORD: &str = "{HOME_MARK}";', 'ссылка DISCORD')

for _c, _u in (('WEBSITE', 'https://getartcraft.com'), ('APP_PAGE', 'https://getartcraft.com/apps/pdfcraft')):
    edit('crates/engine/src/links.rs', f'pub const {_c}: &str = "{_u}";', f'pub const {_c}: &str = "{HOME_MARK}";', f'ссылка {_c}')
# В шапке вместо Discord — «Все приложения»; на стартовой странице нет карточки чужого сообщества; ссылка в «О программе» одна.
edit(U + 'chrome.rs', '                    .label("Discord")\n                    .icon(IconId::new("messages-square"))\n                    .tooltip(tl!("Join the ArtCraft Discord"))',
     '                    .label("Все приложения")\n                    .icon(IconId::new("grid"))\n                    .tooltip("Вернуться на главную страницу со всеми приложениями")', 'кнопка «Все приложения»')
edit(U + 'home.rs', 'let community_card = !app.community_card_closed && !app.embedded;', 'let community_card = false && !app.community_card_closed && !app.embedded;', 'стартовая страница без карточки сообщества')
edit(U + 'dialogs/about.rs', '        pdfcraft_engine::links::LINKS\n            .iter()\n            .enumerate()\n', '        pdfcraft_engine::links::LINKS\n            .iter()\n            .enumerate()\n            .filter(|(i, l)| *i == 0 || l.command == "help.github")\n', 'ссылки в «О программе»')

# 3. Значок и название программы (id, папки настроек и ключи не трогаем).
edit(U + 'lib.rs', '../../../assets/app-icon/hicolor/128x128/apps/ai.storyteller.pdfcraft.png', '../../../studio/web/apple-touch-icon.png', 'значок программы')
edit(U + 'menus.rs', 'pub(crate) const APP_NAME: &str = "PdfCraft";', f'pub(crate) const APP_NAME: &str = "{NAME}";', 'название: menus.rs')
edit(U + 'app.rs', '.map_or_else(|| "PdfCraft".to_owned(), |name| format!("{name}{mark} — PdfCraft"))',
     f'.map_or_else(|| "{NAME}".to_owned(), |name| format!("{{name}}{{mark}} — {NAME}"))', 'название в заголовке')

# 6. Переводы: название программы и наши строки, которых нет в общем каталоге.
i18n = os.environ.get('CRAFT_I18N_DIR', '')
cat = pathlib.Path(i18n) / 'locales/ru/pdfcraft.tsv' if i18n else None
if not cat or not cat.is_file():
    sys.exit('prepare.py: CRAFT_I18N_DIR не задан или в нём нет locales/ru/pdfcraft.tsv — без него интерфейс был бы английским.')


def rows(text):
    for line in text.split('\n'):
        if line.startswith('#') or '\t' not in line:
            continue
        cols = line.split('\t')
        if len(cols) == 2:  # наш каталог прошлых выпусков: English <TAB> Русский
            cols = [''] + cols
        yield cols[0], cols[1], '\t'.join(cols[2:])


# Подписи стартового экрана, которые у нас звучат иначе: файлы хранятся на сервере, помощник обращается к модели.
OWN = {
    'An open-source PDF workbench — local, private, and scriptable.': 'Просмотр, правка и подготовка PDF-документов.',
    'PdfCraft works offline. No telemetry, no account, and no cloud processing unless you add a provider.':
        'Документ открывается прямо в браузере, а сохраняется на сервере или на вашем компьютере. '
        'Когда вы обращаетесь к помощнику, он передаёт языковой модели текст документа.',
}
changed = added = 0
for f in (cat, cat.with_name('common.tsv')):
    if not f.is_file():
        continue
    lines = f.read_text(encoding='utf-8').split('\n')
    for i, line in enumerate(lines):
        if line.startswith('#') or line.count('\t') < 2:
            continue
        ctx, src, tr = line.split('\t', 2)
        if 'Discord' in src and ctx == '':
            # Ссылка на сообщество исходного проекта у нас ведёт на главную страницу со всеми приложениями.
            tr = 'Все\\nприложения' if '\\n' in src else 'Все приложения'
            lines[i] = '\t'.join([ctx, src, tr])
            changed += 1
        elif src in OWN:
            lines[i] = '\t'.join([ctx, src, OWN.pop(src)])
            changed += 1
        elif UPSTREAM_NAME in tr:
            lines[i] = '\t'.join([ctx, src, tr.replace(UPSTREAM_NAME, NAME)])
            changed += 1
    if f == cat:
        have = {(c, s) for c, s, _ in rows('\n'.join(lines))}
        common = cat.with_name('common.tsv')
        if common.is_file():
            have |= {(c, s) for c, s, _ in rows(common.read_text(encoding='utf-8'))}
        extra = [(c, s, t.replace(UPSTREAM_NAME, NAME)) for c, s, t in rows((ROOT / 'studio/i18n/ru-extra.tsv').read_text(encoding='utf-8'))
                 if t and (c, s) not in have]
        extra += [e for e in [('', UPSTREAM_NAME, NAME)] if (e[0], e[1]) not in have and e[:2] not in {x[:2] for x in extra}]
        if extra:
            while lines and lines[-1] == '':
                lines.pop()
            lines += ['\t'.join(e) for e in extra] + ['']
            added = len(extra)
    f.write_text('\n'.join(lines), encoding='utf-8')
done.append(f'+ переводы: название в {changed} строках, добавлено наших строк: {added}')

if OWN:
    stop('locales/ru/pdfcraft.tsv', 'подписи стартового экрана', f'нет строк: {list(OWN)}')

# === Фирменная тема внутри редактора ===

# «Стереть со страницы»: инструмент помощника (studio/bridge/page_erase.rs).
shutil.copyfile(ROOT / 'studio/bridge/page_erase.rs', ROOT / 'crates/ui-egui/src/page_erase.rs')
# «Отметить все» на скане молчала: коротко «Совпадений нет» не заметно и не объясняет, что делать.
edit('crates/ui-egui/src/tools/redact_ui/dialogs.rs', 'tl!("No matches.").to_string()', 'tl!("Nothing found. If the page is a scan, it is a picture with no text: ask the assistant to erase the line.").to_string()', 'поиск и скрытие: пустой результат')
# Скан хранится одной картинкой JPEG: вырезать из неё область, а не удалять всю страницу (studio/bridge/jpeg_clear.rs).
shutil.copyfile(ROOT / 'studio/bridge/jpeg_clear.rs', ROOT / 'crates/redact/src/jpeg_clear.rs')
edit('crates/redact/src/lib.rs', '\nmod interp;\n', '\nmod interp;\nmod jpeg_clear;\npub use jpeg_clear::images_lost;\n', 'часть скана: модуль')
edit('crates/redact/Cargo.toml', 'craft-xml = { workspace = true }\n', 'craft-xml = { workspace = true }\ncraft-jpeg = { workspace = true }\n', 'часть скана: зависимость')
edit('Cargo.lock', 'name = "pdfcraft-redact"\nversion = "0.23.1"\ndependencies = [\n "aho-corasick",\n', 'name = "pdfcraft-redact"\nversion = "0.23.1"\ndependencies = [\n "aho-corasick",\n "craft-jpeg",\n', 'часть скана: Cargo.lock')
edit('crates/redact/src/interp.rs', 'match image::clear(doc, s, &gs.ctm, scope.rects, &mut *scope.images) {', 'match crate::jpeg_clear::clear(doc, s, &gs.ctm, scope.rects).map_or_else(|| image::clear(doc, s, &gs.ctm, scope.rects, &mut *scope.images), Ok) {', 'часть скана: вырезание')
edit('crates/redact/src/interp.rs', '                Err(()) => {\n                    scope.report.images_removed += 1;', '                Err(()) => {\n                    crate::jpeg_clear::note_lost();\n                    scope.report.images_removed += 1;', 'часть скана: счёт удалённых целиком')
edit('crates/engine/src/lib.rs', 'pub use pdfcraft_redact::redacted_file_name;\n', 'pub use pdfcraft_redact::redacted_file_name;\npub use pdfcraft_redact::images_lost;\n', 'часть скана: счёт для интерфейса')
edit('crates/ui-egui/src/lib.rs', 'pub use redact_ui::{', 'mod page_erase;\npub use redact_ui::{', 'стереть со страницы: модуль')
edit('crates/ui-egui/src/control/requests.rs', '        "ui.commands" => Ok(app.commands()),\n', '        "ui.commands" => Ok(app.commands()),\n        "ui.studio.erase" => crate::page_erase::erase(app, ctx, p),\n', 'стереть со страницы: метод')

# Фирменная тема внутри редактора (studio/bridge/dwr_theme.rs, один на все наши программы): тёмная тема получает
# графитовые поверхности и приглушённый фиолетовый акцент, пока на странице выбрана «Фирменная».
U = 'crates/ui-egui/src/'
shutil.copyfile(ROOT / 'studio/bridge/dwr_theme.rs', ROOT / U / 'dwr_theme.rs')
edit(U + 'lib.rs', 'mod chrome;\n', 'mod chrome;\npub mod dwr_theme;\n', 'фирменная тема: модуль')
PAGE_BRAND = 'eframe::web_sys::window().and_then(|w| w.document()).and_then(|d| d.document_element()).is_some_and(|e| e.class_name().split_whitespace().any(|c| c == "studio-brand"))'


def brand_tokens(path, keep=(), **kinds):
    """Метод Tokens::brand(): каждое поле-цвет перекрашивается само (auto), кроме перечисленных."""
    s = (ROOT / path).read_text(encoding='utf-8')
    body = s.split('pub struct Tokens {', 1)[1].split('\n}', 1)[0]
    fields = [l.split(':')[0].replace('pub', '').strip() for l in body.splitlines() if l.strip().startswith('pub ') and l.strip().endswith(': Color32,')]
    how = {f: k for k, fs in kinds.items() for f in fs}
    lost = [f for f in list(how) + list(keep) if f not in fields]
    if lost or len(fields) < 15:
        stop(path, 'фирменная тема: цвета', f'нет полей: {lost}, всего {len(fields)}')
    fixed = {'solid': 'crate::dwr_theme::VIOLET', 'hover': 'crate::dwr_theme::VIOLET_HOVER', 'white': 'Color32::WHITE', 'ink': 'Color32::from_rgb(0x16, 0x12, 0x28)'}
    rows = ''.join(f'            {f}: ' + (fixed.get(how.get(f)) or f'crate::dwr_theme::{how.get(f, "auto")}(self.{f})') + ',\n' for f in fields if f not in keep)
    (ROOT / path).write_text(s + f"""
impl Tokens {{
    /// Эти же цвета в фирменной теме (crate::dwr_theme).
    pub(crate) fn brand(self) -> Self {{
        Tokens {{
{rows}            ..self
        }}
    }}
}}
""", encoding='utf-8')
    done.append(f'+ фирменная тема: {len(fields)} цветов')


edit(U + 'app.rs', '            root.set_theme(theme);\n        }\n', """            root.set_theme(theme);
        }
        if crate::dwr_theme::on()
            && let Some(def) = crate::dwr_theme::theme("craft.graphite")
        {
            root = root.library_theme(def);
        }
""", 'фирменная тема: корень')
edit(U + 'app.rs', '    fn raw_input_hook(&mut self, ctx: &egui::Context, raw: &mut egui::RawInput) {\n', '    fn raw_input_hook(&mut self, ctx: &egui::Context, raw: &mut egui::RawInput) {\n        #[cfg(target_arch = "wasm32")]\n        if crate::dwr_theme::set(' + PAGE_BRAND + ') {\n            ctx.request_repaint();\n        }\n', 'фирменная тема: со страницы')

print('prepare.py:', NAME)
for d in done:
    print('  ', d)

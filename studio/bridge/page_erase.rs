//! AI PDF: «стереть со страницы» для помощника — закрасить место цветом бумаги и по-настоящему удалить то, что под
//! ним (текст, часть скана), одним шагом истории. Наш файл (studio/bridge/page_erase.rs), в исходный код его кладёт
//! studio/build/prepare.py.
use pdfcraft_engine::{Edit, rect_quad};
use serde_json::{Value, json};

use crate::canvas::PageXform;
use crate::{PdfCraftApp, RedactPrefs};

const MAX_RECTS: usize = 40;

fn colour(p: &Value) -> [f64; 3] {
    let at = |i: usize| p.get("fill").and_then(|f| f.get(i)).and_then(Value::as_f64).filter(|v| v.is_finite()).map_or(1.0, |v| v.clamp(0.0, 1.0));
    [at(0), at(1), at(2)]
}

/// `{"rects": [[x0, y0, x1, y1]…] (доли 0–1 от окна редактора), "fill": [r, g, b]}` или `{"text": "…", "fill"}`.
pub(crate) fn erase(app: &mut PdfCraftApp, ctx: &egui::Context, p: &Value) -> Result<Value, String> {
    let prefs = RedactPrefs { fill: Some(colour(p)), opacity: 1.0, ..RedactPrefs::default() };
    let (at, id) = app.active_ids().ok_or("Документ не открыт")?;
    let author = app.comment_prefs.author.clone();
    let mut edits = Vec::new();
    let mut pages: Vec<usize> = Vec::new();
    {
        let doc = app.session.get(id).ok_or("Документ не открыт")?;
        if doc.redaction_marks() > 0 {
            return Err("На страницах уже есть метки сокрытия: сначала примените или уберите их".into());
        }
        if let Some(text) = p.get("text").and_then(Value::as_str).map(str::trim).filter(|t| !t.is_empty()) {
            let config = pdfcraft_render::RenderConfig { password: doc.password.as_deref().map(std::sync::Arc::from), ..Default::default() };
            let mut r = pdfcraft_render::PageRenderer::new(doc.bytes.clone(), config);
            for (page, info) in doc.info.pages.iter().enumerate() {
                let out = r.render(pdfcraft_render::RenderRequest { page, kind: pdfcraft_render::RequestKind::Text, scale: 1.0, ..Default::default() });
                let Some(found) = out.text else { continue };
                for hit in found.find_opts(text, false, false) {
                    let quads: Vec<[f64; 8]> = found.line_rects(hit).into_iter().map(|r| info.view_rect_to_quad(r)).collect();
                    if !quads.is_empty() {
                        edits.push(prefs.mark(page, quads, &author));
                        pages.push(page);
                    }
                }
            }
        } else {
            let view = app.views.get(at).ok_or("Документ не открыт")?;
            let screen = ctx.content_rect();
            let rotation = view.view.rotation;
            for r in p.get("rects").and_then(Value::as_array).into_iter().flatten().take(MAX_RECTS) {
                let n = |i: usize| r.get(i).and_then(Value::as_f64).filter(|v| v.is_finite()).map(|v| v.clamp(0.0, 1.0) as f32);
                let (Some(x0), Some(y0), Some(x1), Some(y1)) = (n(0), n(1), n(2), n(3)) else { continue };
                let point = |x: f32, y: f32| egui::pos2(screen.left() + screen.width() * x, screen.top() + screen.height() * y);
                let area = egui::Rect::from_two_pos(point(x0, y0), point(x1, y1));
                let Some(placed) = view.session.placed.iter().find(|q| q.rect.contains(area.center())) else { continue };
                let Some(info) = doc.info.pages.get(placed.page) else { continue };
                let area = area.intersect(placed.rect);
                let xf = PageXform::of(placed, rotation, (info.width, info.height));
                let user = |q: egui::Pos2| {
                    let (vx, vy) = xf.screen_to_view(q);
                    let u = info.view_to_user(vx, vy);
                    [f64::from(u[0]), f64::from(u[1])]
                };
                let (a, b) = (user(area.min), user(area.max));
                edits.push(prefs.mark(placed.page, vec![rect_quad([a[0], a[1], b[0], b[1]])], &author));
                pages.push(placed.page);
            }
        }
    }
    let count = edits.len();
    if count == 0 {
        return Ok(json!({ "erased": 0 }));
    }
    pages.sort_unstable();
    pages.dedup();
    edits.push(Edit::ApplyRedactions { pages: Some(pages.clone()) });
    let lost = pdfcraft_engine::images_lost();
    if !app.apply_edit(ctx, Edit::Batch { label: "Erase".into(), edits }) {
        return Err("Документ не дал изменить страницу: возможно, он защищён от правки".into());
    }
    if pdfcraft_engine::images_lost() != lost {
        // Картинку под областью нельзя вырезать частично, и движок убрал её целиком: возвращаем страницу как было.
        app.undo(ctx);
        return Err("Стереть можно только вместе со всей картинкой: у неё особый формат. Страницу я оставил как была".into());
    }
    app.renew_recovery(id);
    Ok(json!({ "erased": count, "pages": pages.iter().map(|p| p + 1).collect::<Vec<_>>() }))
}

//! AI PDF: удаление части скана. Исходный движок удалял картинку JPEG целиком, даже если стирали одну строку, а сканы
//! почти всегда хранятся как JPEG. Здесь картинка раскодируется, пиксели под областью заменяются цветом бумаги вокруг
//! неё, и картинка кодируется заново: стёртого в файле не остаётся, остальная страница на месте.
//! Наш файл (studio/bridge/jpeg_clear.rs), в исходный код его кладёт studio/build/prepare.py.
use std::sync::atomic::{AtomicUsize, Ordering};

use pdfcraft_content::{Matrix, overlaps};
use pdfcraft_cos::{Document, Object, Stream};

use crate::image::{MAX_PIXELS, components};

/// Сколько картинок пришлось удалить целиком, потому что часть из них вырезать нельзя (за время работы программы).
static LOST: AtomicUsize = AtomicUsize::new(0);

pub fn images_lost() -> usize {
    LOST.load(Ordering::Relaxed)
}

pub(crate) fn note_lost() {
    LOST.fetch_add(1, Ordering::Relaxed);
}

const QUALITY: u8 = 93;

fn is_jpeg(s: &Stream) -> bool {
    let dct = |f: &Object| f.as_name().is_some_and(|n| matches!(n, b"DCTDecode" | b"DCT"));
    match s.dict.get(b"Filter") {
        Some(f @ Object::Name(_)) => dct(f),
        Some(Object::Array(a)) => a.len() == 1 && a.iter().all(dct),
        _ => false,
    }
}

/// То же, что `image::clear`, для JPEG: `None` — не JPEG или такой прочитать нельзя, `Some(None)` — область мимо.
pub(crate) fn clear(doc: &Document, s: &Stream, ctm: &Matrix, rects: &[[f64; 4]]) -> Option<Option<Stream>> {
    if !is_jpeg(s) || s.dict.contains(b"SMask") || s.dict.contains(b"Mask") || matches!(s.dict.get(b"ImageMask"), Some(Object::Bool(true))) {
        return None;
    }
    let n = components(doc, s).filter(|n| matches!(n, 1 | 3))?;
    let mut limits = craft_jpeg::Limits::default();
    limits.max_pixels = MAX_PIXELS;
    // Преобразование цвета: метка Adobe в самом JPEG, иначе запись /ColorTransform рядом с ним.
    let entry = s.dict.get(b"DecodeParms").map(|p| crate::globals::followed(doc, p)).and_then(|p| {
        let first = match &*p {
            Object::Array(a) => crate::globals::followed(doc, a.first()?).as_dict().cloned(),
            other => other.as_dict().cloned(),
        };
        first.and_then(|d| d.int(b"ColorTransform")).and_then(|c| u8::try_from(c).ok())
    });
    let img = craft_jpeg::decode(&s.raw, &limits, craft_jpeg::adobe_transform(&s.raw).or(entry)).ok()?;
    let (w, h) = (usize::try_from(img.width).ok()?, usize::try_from(img.height).ok()?);
    let craft_jpeg::Samples::U8(mut px) = img.samples else { return None };
    if w == 0 || h == 0 || usize::from(img.components) != n || px.len() != w.checked_mul(h)?.checked_mul(n)? {
        return None;
    }
    let mut hit = vec![false; w.checked_mul(h)?];
    let mut any = false;
    for (j, row) in hit.chunks_exact_mut(w).enumerate() {
        // Начало координат картинки — слева внизу, строка 0 — верхняя.
        let (v0, v1) = (1.0 - (j + 1) as f64 / h as f64, 1.0 - j as f64 / h as f64);
        let band = ctm.bbox([0.0, v0, 1.0, v1]);
        let near: Vec<[f64; 4]> = rects.iter().copied().filter(|r| overlaps(*r, band, 0.0)).collect();
        if near.is_empty() {
            continue;
        }
        for (i, cell) in row.iter_mut().enumerate() {
            let b = ctm.bbox([i as f64 / w as f64, v0, (i + 1) as f64 / w as f64, v1]);
            if near.iter().any(|r| overlaps(*r, b, 0.0)) {
                *cell = true;
                any = true;
            }
        }
    }
    if !any {
        return Some(None);
    }
    let paper = around(&px, &hit, w, n);
    for (p, cell) in px.chunks_exact_mut(n).zip(&hit) {
        if *cell {
            for (v, c) in p.iter_mut().zip(paper) {
                *v = c;
            }
        }
    }
    let coded = craft_jpeg::encode_baseline_low_memory(&px, w, h, n, QUALITY, craft_jpeg::ChromaSubsampling::S444, &[]).ok()?;
    let mut dict = s.dict.clone();
    for key in [b"Length".as_slice(), b"DecodeParms", b"DP", b"Alternates", b"F", b"FFilter", b"FDecodeParms"] {
        dict.remove(key);
    }
    dict.set(b"Width".to_vec(), Object::Int(i64::try_from(w).ok()?));
    dict.set(b"Height".to_vec(), Object::Int(i64::try_from(h).ok()?));
    dict.set(b"BitsPerComponent".to_vec(), Object::Int(8));
    dict.set(b"Filter".to_vec(), Object::name("DCTDecode"));
    Some(Some(Stream::from_raw(dict, coded)))
}

/// Медиана пикселей, которые граничат со стираемой областью снаружи: цвет бумаги. Стёртые пиксели в расчёт не идут.
fn around(px: &[u8], hit: &[bool], w: usize, n: usize) -> [u8; 3] {
    let mut counts = [[0u32; 256]; 3];
    let mut total = 0u32;
    for (at, inside) in hit.iter().enumerate() {
        if *inside {
            continue;
        }
        let x = at % w;
        let side = (x > 0 && at.checked_sub(1).and_then(|i| hit.get(i)) == Some(&true)) || (x + 1 < w && hit.get(at + 1) == Some(&true));
        let above = at.checked_sub(w).and_then(|i| hit.get(i)) == Some(&true) || hit.get(at + w) == Some(&true);
        if !(side || above) {
            continue;
        }
        let Some(p) = px.get(at * n..(at + 1) * n) else { continue };
        total += 1;
        for (c, v) in counts.iter_mut().zip(p) {
            if let Some(slot) = c.get_mut(usize::from(*v)) {
                *slot += 1;
            }
        }
    }
    let mut out = [255u8; 3];
    if total == 0 {
        return out;
    }
    for (o, c) in out.iter_mut().zip(&counts) {
        let mut seen = 0u32;
        for (v, k) in c.iter().enumerate() {
            seen += *k;
            if seen * 2 >= total && seen > 0 {
                *o = u8::try_from(v).unwrap_or(255);
                break;
            }
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::around;

    #[test]
    fn paper_is_taken_from_outside_the_erased_part() {
        // Белый лист, внутри области — чёрные буквы: цвет бумаги не должен стать чёрным.
        let (w, h) = (8usize, 5usize);
        let mut px = vec![240u8; w * h];
        let mut hit = vec![false; w * h];
        for y in 1..4 {
            for x in 2..6 {
                hit[y * w + x] = true;
                px[y * w + x] = 0;
            }
        }
        assert_eq!(around(&px, &hit, w, 1)[0], 240);
    }
}

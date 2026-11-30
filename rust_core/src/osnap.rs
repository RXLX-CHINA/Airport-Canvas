//! Object-snap (osnap) engine — the "AutoCAD feel" layer.
//!
//! Unlike the diagnostic join pass, nothing here modifies geometry: the engine
//! only *reports* candidate snap points for the cursor. The caller decides
//! whether the user's pick lands on one, which is exactly how CAD osnap behaves
//! (intent-driven, never a silent batch rewrite).
//!
//! Priority, highest first: endpoint > intersection > midpoint > nearest.

use std::collections::HashMap;

use serde_json::Value;

const CELL: f64 = 1.0; // metres

#[derive(Clone, Copy)]
struct Segment {
    a: [f64; 2],
    b: [f64; 2],
    line: u32,
}

pub struct SnapEngine {
    segs: Vec<Segment>,
    verts: Vec<[f64; 2]>,
    vert_cells: HashMap<(i64, i64), Vec<u32>>,
    seg_cells: HashMap<(i64, i64), Vec<u32>>,
}

#[derive(Clone, Copy)]
pub struct SnapHit {
    pub kind: u8, // 0 endpoint, 1 intersection, 2 midpoint, 3 nearest
    pub point: [f64; 2],
    pub distance: f64,
}

impl SnapHit {
    pub fn kind_name(&self) -> &'static str {
        match self.kind {
            0 => "endpoint",
            1 => "intersection",
            2 => "midpoint",
            _ => "nearest",
        }
    }
}

fn dist2(a: [f64; 2], b: [f64; 2]) -> f64 {
    let (dx, dy) = (a[0] - b[0], a[1] - b[1]);
    dx * dx + dy * dy
}

fn project(p: [f64; 2], a: [f64; 2], b: [f64; 2]) -> [f64; 2] {
    let (dx, dy) = (b[0] - a[0], b[1] - a[1]);
    let len2 = dx * dx + dy * dy;
    if len2 <= 0.0 {
        return a;
    }
    let mut t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / len2;
    if t < 0.0 {
        t = 0.0;
    } else if t > 1.0 {
        t = 1.0;
    }
    [a[0] + dx * t, a[1] + dy * t]
}

fn segment_intersection(s1: Segment, s2: Segment) -> Option<[f64; 2]> {
    let (p, r) = (s1.a, [s1.b[0] - s1.a[0], s1.b[1] - s1.a[1]]);
    let (q, s) = (s2.a, [s2.b[0] - s2.a[0], s2.b[1] - s2.a[1]]);
    let denom = r[0] * s[1] - r[1] * s[0];
    // Relative test: a 3400 m segment and a 0.1 m collinear stub give a tiny
    // absolute cross product, and the textbook t/u formulas then produce a
    // spurious "intersection" out of cancellation. Treat that as parallel.
    let scale = (r[0] * r[0] + r[1] * r[1]).sqrt() * (s[0] * s[0] + s[1] * s[1]).sqrt();
    if denom.abs() <= 1e-9 * scale.max(1e-12) {
        return None;
    }
    let (qpx, qpy) = (q[0] - p[0], q[1] - p[1]);
    let t = (qpx * s[1] - qpy * s[0]) / denom;
    let u = (qpx * r[1] - qpy * r[0]) / denom;
    if (0.0..=1.0).contains(&t) && (0.0..=1.0).contains(&u) {
        Some([p[0] + r[0] * t, p[1] + r[1] * t])
    } else {
        None
    }
}

fn cell_of(p: [f64; 2]) -> (i64, i64) {
    ((p[0] / CELL).floor() as i64, (p[1] / CELL).floor() as i64)
}

impl SnapEngine {
    /// `lines` mirrors the render frame: polylines of world coordinates.
    pub fn new(lines: &[Vec<[f64; 2]>]) -> Self {
        let mut segs = Vec::new();
        let mut verts = Vec::new();
        for (li, line) in lines.iter().enumerate() {
            verts.extend_from_slice(line);
            for w in line.windows(2) {
                segs.push(Segment { a: w[0], b: w[1], line: li as u32 });
            }
        }

        let mut vert_cells: HashMap<(i64, i64), Vec<u32>> = HashMap::new();
        for (i, v) in verts.iter().enumerate() {
            vert_cells.entry(cell_of(*v)).or_default().push(i as u32);
        }
        let mut seg_cells: HashMap<(i64, i64), Vec<u32>> = HashMap::new();
        for (i, s) in segs.iter().enumerate() {
            // Rasterise: a 3 km diagonal must not fill its bounding box.
            let len = dist2(s.a, s.b).sqrt();
            let steps = ((len / (CELL * 0.25)).ceil() as usize).max(1);
            let mut last: Option<(i64, i64)> = None;
            for k in 0..=steps {
                let t = k as f64 / steps as f64;
                let p = [s.a[0] + (s.b[0] - s.a[0]) * t, s.a[1] + (s.b[1] - s.a[1]) * t];
                let c = cell_of(p);
                if last != Some(c) {
                    seg_cells.entry(c).or_default().push(i as u32);
                    last = Some(c);
                }
            }
        }
        SnapEngine { segs, verts, vert_cells, seg_cells }
    }

    pub fn from_json(payload: &str) -> Option<Self> {
        let doc: Value = serde_json::from_str(payload).ok()?;
        let lines: Vec<Vec<[f64; 2]>> = doc
            .get("lines")?
            .as_array()?
            .iter()
            .map(|line| {
                line.as_array()
                    .map(|pts| {
                        pts.iter()
                            .filter_map(|p| {
                                let xy = p.as_array()?;
                                Some([xy.first()?.as_f64()?, xy.get(1)?.as_f64()?])
                            })
                            .collect()
                    })
                    .unwrap_or_default()
            })
            .collect();
        Some(Self::new(&lines))
    }

    fn cells_around(&self, cursor: [f64; 2], radius: f64) -> Vec<(i64, i64)> {
        let (cx, cy) = cell_of(cursor);
        let span = (radius / CELL).ceil() as i64 + 1;
        let mut out = Vec::with_capacity(((2 * span + 1) * (2 * span + 1)) as usize);
        for dx in -span..=span {
            for dy in -span..=span {
                out.push((cx + dx, cy + dy));
            }
        }
        out
    }

    /// Best snap point for `cursor` within `radius` world units.
    pub fn query(&self, cursor: [f64; 2], radius: f64) -> Option<SnapHit> {
        if radius <= 0.0 {
            return None;
        }
        let r2 = radius * radius;
        let mut best: Option<SnapHit> = None;
        let mut consider = |kind: u8, point: [f64; 2]| {
            let d2 = dist2(point, cursor);
            if d2 > r2 {
                return;
            }
            let d = d2.sqrt();
            let better = match best {
                None => true,
                Some(h) => kind < h.kind || (kind == h.kind && d < h.distance),
            };
            if better {
                best = Some(SnapHit { kind, point, distance: d });
            }
        };

        let cells = self.cells_around(cursor, radius);
        let mut seen_segs: Vec<u32> = Vec::new();
        let mut seen_verts: Vec<u32> = Vec::new();
        for c in &cells {
            if let Some(list) = self.seg_cells.get(c) {
                seen_segs.extend_from_slice(list);
            }
            if let Some(list) = self.vert_cells.get(c) {
                seen_verts.extend_from_slice(list);
            }
        }
        seen_segs.sort_unstable();
        seen_segs.dedup();
        seen_verts.sort_unstable();
        seen_verts.dedup();

        for i in &seen_verts {
            consider(0, self.verts[*i as usize]);
        }
        for i in &seen_segs {
            let s = self.segs[*i as usize];
            consider(2, [(s.a[0] + s.b[0]) * 0.5, (s.a[1] + s.b[1]) * 0.5]);
            let p = project(cursor, s.a, s.b);
            consider(3, p);
        }
        for i in 0..seen_segs.len() {
            for j in (i + 1)..seen_segs.len() {
                let (s1, s2) = (self.segs[seen_segs[i] as usize], self.segs[seen_segs[j] as usize]);
                if s1.line == s2.line {
                    continue;
                }
                if let Some(p) = segment_intersection(s1, s2) {
                    consider(1, p);
                }
            }
        }
        best
    }
}
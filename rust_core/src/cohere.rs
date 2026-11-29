//! Tolerance model and topological coherence (AutoCAD-style invariants).
//!
//! Two distinct notions, deliberately separated:
//! * `TOL`   (1 µm)  – coincidence tolerance: vertices closer than this are the
//!                     same vertex. Used for snapping, never for rounding.
//! * `GAP_TOL` (1 mm) – "should touch but does not" detector: a pair of vertices
//!                     in (0, GAP_TOL] is a topological defect (a visible
//!                     shortfall or sliver once zoomed in).
//!
//! No grid rounding anywhere: that is what produced the 0.1 mm offsets in the
//! Python fallback and the "short by a bit" artefact.

use std::collections::HashMap;

pub const TOL: f64 = 1e-6;
pub const GAP_TOL: f64 = 1e-3;

const CELL: f64 = 1e-4; // bucket size for the spatial hash (>> TOL)

/// Read-only vertex index; safe to share across rayon threads.
pub struct SnapIndex {
    cells: HashMap<(i64, i64), Vec<[f64; 2]>>,
}

fn cell_of(p: [f64; 2]) -> (i64, i64) {
    ((p[0] / CELL).floor() as i64, (p[1] / CELL).floor() as i64)
}

impl SnapIndex {
    pub fn build(points: impl IntoIterator<Item = [f64; 2]>) -> Self {
        let mut cells: HashMap<(i64, i64), Vec<[f64; 2]>> = HashMap::new();
        for p in points {
            cells.entry(cell_of(p)).or_default().push(p);
        }
        SnapIndex { cells }
    }

    /// Exact vertex within `tol` of `p`, preferring the closest one.
    pub fn nearest(&self, p: [f64; 2], tol: f64) -> Option<[f64; 2]> {
        let (cx, cy) = cell_of(p);
        let mut best: Option<([f64; 2], f64)> = None;
        for dx in -1..=1 {
            for dy in -1..=1 {
                if let Some(bucket) = self.cells.get(&(cx + dx, cy + dy)) {
                    for q in bucket {
                        let d = (q[0] - p[0]).hypot(q[1] - p[1]);
                        if d <= tol && (best.is_none() || d < best.unwrap().1) {
                            best = Some((*q, d));
                        }
                    }
                }
            }
        }
        best.map(|(q, _)| q)
    }

    /// Snap every vertex of a polyline onto existing vertices (no rounding).
    /// Returns the corrected polyline and how many vertices were moved.
    pub fn snap_polyline(&self, line: &[[f64; 2]]) -> (Vec<[f64; 2]>, usize) {
        let mut moved = 0;
        let out = line
            .iter()
            .map(|p| match self.nearest(*p, TOL) {
                Some(q) => {
                    if q != *p {
                        moved += 1;
                    }
                    q
                }
                None => *p,
            })
            .collect();
        (out, moved)
    }

    /// Close a cut end onto a neighbouring endpoint: if either end of the open
    /// polyline is within TOL of an existing vertex, take that exact vertex.
    pub fn close_ends(&self, line: &mut Vec<[f64; 2]>) -> usize {
        let mut moved = 0;
        if let Some(first) = line.first().copied() {
            if let Some(q) = self.nearest(first, TOL) {
                if q != first {
                    line[0] = q;
                    moved += 1;
                }
            }
        }
        if let Some(last) = line.last().copied() {
            if let Some(q) = self.nearest(last, TOL) {
                if q != last {
                    let n = line.len();
                    line[n - 1] = q;
                    moved += 1;
                }
            }
        }
        moved
    }
}

#[derive(Default)]
pub struct Coherence {
    /// Vertex pairs that almost coincide (0 < d <= GAP_TOL): topological defects.
    pub near_miss: usize,
    /// Largest gap among those pairs (metres).
    pub worst_gap: f64,
    /// Duplicate consecutive vertices inside one polyline.
    pub duplicate_verts: usize,
    pub vertices: usize,
}

/// Topological health check over a set of polylines.
pub fn validate(lines: &[Vec<[f64; 2]>]) -> Coherence {
    let mut report = Coherence::default();
    let mut all: Vec<[f64; 2]> = Vec::new();
    for line in lines {
        report.vertices += line.len();
        for w in line.windows(2) {
            if w[0] == w[1] {
                report.duplicate_verts += 1;
            }
        }
        all.extend_from_slice(line);
    }
    let mut cells: HashMap<(i64, i64), Vec<[f64; 2]>> = HashMap::new();
    let cell = GAP_TOL;
    for p in &all {
        cells
            .entry(((p[0] / cell).floor() as i64, (p[1] / cell).floor() as i64))
            .or_default()
            .push(*p);
    }
    for p in &all {
        let (cx, cy) = ((p[0] / cell).floor() as i64, (p[1] / cell).floor() as i64);
        for dx in -1..=1 {
            for dy in -1..=1 {
                if let Some(bucket) = cells.get(&(cx + dx, cy + dy)) {
                    for q in bucket {
                        if q == p {
                            continue;
                        }
                        let d = (q[0] - p[0]).hypot(q[1] - p[1]);
                        if d > 0.0 && d <= GAP_TOL {
                            report.near_miss += 1;
                            if d > report.worst_gap {
                                report.worst_gap = d;
                            }
                        }
                    }
                }
            }
        }
    }
    report.near_miss /= 2;
    report
}

#[derive(Default, Clone, Copy)]
pub struct JoinReport {
    pub endpoints_snapped: usize,
    pub points_inserted: usize,
    pub lines_changed: usize,
}

/// Closest point on segment `a..b` to `p`, plus its parameter `t` in [0, 1].
fn project_on_segment(p: [f64; 2], a: [f64; 2], b: [f64; 2]) -> ([f64; 2], f64) {
    let (dx, dy) = (b[0] - a[0], b[1] - a[1]);
    let len2 = dx * dx + dy * dy;
    if len2 <= 0.0 {
        return (a, 0.0);
    }
    let mut t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / len2;
    if t < 0.0 {
        t = 0.0;
    }
    if t > 1.0 {
        t = 1.0;
    }
    ([a[0] + dx * t, a[1] + dy * t], t)
}

/// ACAD-style "endpoint onto line" join.
///
/// Every open end within `gap_tol` of another segment is projected onto that
/// segment, and the *same* f64 coordinate is inserted into the target polyline
/// so both sides share one vertex exactly (no 1 µm residue, no sliver).
///
/// Closed rings (`first == last`) are left alone, and a polyline never joins to
/// its own adjacent segments.
pub fn join_endpoints_to_lines(lines: &mut [Vec<[f64; 2]>], gap_tol: f64) -> JoinReport {
    #[derive(Clone, Copy)]
    struct Seg {
        line: usize,
        idx: usize,
        a: [f64; 2],
        b: [f64; 2],
    }

    let mut report = JoinReport::default();
    let mut segs: Vec<Seg> = Vec::new();
    for (li, line) in lines.iter().enumerate() {
        for i in 0..line.len().saturating_sub(1) {
            segs.push(Seg { line: li, idx: i, a: line[i], b: line[i + 1] });
        }
    }
    if segs.is_empty() {
        return report;
    }

    let mut grid: HashMap<(i64, i64), Vec<usize>> = HashMap::new();
    let cell = 1.0f64; // buckets in metres; query covers +-1 bucket >> gap_tol
    let key = |p: [f64; 2]| ((p[0] / cell).floor() as i64, (p[1] / cell).floor() as i64);
    for (si, seg) in segs.iter().enumerate() {
        // Rasterise the segment instead of filling its bounding box: a 3 km
        // diagonal would otherwise touch millions of cells.
        let len = (seg.b[0] - seg.a[0]).hypot(seg.b[1] - seg.a[1]);
        let steps = ((len / (cell * 0.5)).ceil() as usize).max(1);
        let mut last: Option<(i64, i64)> = None;
        for k in 0..=steps {
            let t = k as f64 / steps as f64;
            let p = [seg.a[0] + (seg.b[0] - seg.a[0]) * t, seg.a[1] + (seg.b[1] - seg.a[1]) * t];
            let c = key(p);
            if last != Some(c) {
                grid.entry(c).or_default().push(si);
                last = Some(c);
            }
        }
    }

    // (line, endpoint_index) -> exact replacement vertex
    let mut fixes: Vec<(usize, usize, [f64; 2])> = Vec::new();
    // (target_line, target_seg) -> points to insert (t, point)
    let mut inserts: HashMap<(usize, usize), Vec<(f64, [f64; 2])>> = HashMap::new();

    for (li, line) in lines.iter().enumerate() {
        if line.len() < 2 || line.first() == line.last() {
            continue;
        }
        let n = line.len();
        for (end_index, end_point) in [(0usize, line[0]), (n - 1, line[n - 1])] {
            let (cx, cy) = key(end_point);
            let mut best: Option<(f64, usize, f64, [f64; 2])> = None;
            for dx in -1..=1 {
                for dy in -1..=1 {
                    if let Some(bucket) = grid.get(&(cx + dx, cy + dy)) {
                        for &si in bucket {
                            let seg = segs[si];
                            if seg.line == li {
                                continue; // never join a line to itself
                            }
                            let (point, t) = project_on_segment(end_point, seg.a, seg.b);
                            let d = (point[0] - end_point[0]).hypot(point[1] - end_point[1]);
                            if d <= gap_tol && (best.is_none() || d < best.unwrap().0) {
                                best = Some((d, si, t, point));
                            }
                        }
                    }
                }
            }
            if let Some((_, si, t, point)) = best {
                let seg = segs[si];
                fixes.push((li, end_index, point));
                inserts.entry((seg.line, seg.idx)).or_default().push((t, point));
            }
        }
    }

    if fixes.is_empty() {
        return report;
    }

    for (li, end_index, point) in &fixes {
        if lines[*li][*end_index] != *point {
            lines[*li][*end_index] = *point;
            report.endpoints_snapped += 1;
        }
    }

    for ((line_idx, seg_idx), mut points) in inserts {
        let line = &mut lines[line_idx];
        if seg_idx + 1 >= line.len() {
            continue;
        }
        points.sort_by(|a, b| a.0.partial_cmp(&b.0).unwrap_or(std::cmp::Ordering::Equal));
        let mut rebuilt: Vec<[f64; 2]> = Vec::with_capacity(line.len() + points.len());
        for i in 0..line.len() - 1 {
            rebuilt.push(line[i]);
            if i == seg_idx {
                for (_, p) in &points {
                    if rebuilt.last() != Some(p) {
                        rebuilt.push(*p);
                        report.points_inserted += 1;
                    }
                }
            }
        }
        rebuilt.push(line[line.len() - 1]);
        rebuilt.dedup();
        if rebuilt.len() != line.len() {
            report.lines_changed += 1;
        }
        *line = rebuilt;
    }

    report
}
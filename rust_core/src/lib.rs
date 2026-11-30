//! First slice of the Rust core: the hot planar-geometry primitives that the
//! Python pipeline calls ~1.2M times per frame.
//!
//! Arithmetic is deliberately kept identical to the Python implementation
//! (`scene_geometry.py`): same expression order, and CPython >=3.12's
//! compensated summation for `length`.

use pyo3::prelude::*;
use pyo3::types::{PySequence, PyTuple};

type Pt = (f64, f64);

fn as_pt(obj: &Bound<'_, PyAny>) -> PyResult<Pt> {
    if let Ok((x, y)) = obj.extract::<(f64, f64)>() {
        return Ok((x, y));
    }
    let seq: Vec<f64> = obj.extract()?;
    if seq.len() < 2 {
        return Err(pyo3::exceptions::PyValueError::new_err("point needs two coordinates"));
    }
    Ok((seq[0], seq[1]))
}

fn as_points(obj: &Bound<'_, PyAny>) -> PyResult<Vec<Pt>> {
    let seq = obj.downcast::<PySequence>()?;
    let mut out = Vec::with_capacity(seq.len()?);
    for item in seq.try_iter()? {
        out.push(as_pt(&item?)?);
    }
    Ok(out)
}

#[inline]
fn distance(a: Pt, b: Pt) -> f64 {
    cp_hypot2(a.0 - b.0, a.1 - b.1)
}

/// Port of CPython 3.13 `math.hypot` (Modules/mathmodule.c: vector_norm with
/// DoubleLength compensated arithmetic). Bit-for-bit equal to `math.hypot`.
fn cp_hypot2(a: f64, b: f64) -> f64 {
    let (x, y) = (a.abs(), b.abs());
    let max = if y > x { y } else { x };
    vector_norm2(x, y, max, x.is_nan() || y.is_nan())
}

fn frexp(x: f64) -> (f64, i32) {
    if x == 0.0 || !x.is_finite() {
        return (x, 0);
    }
    let bits = x.to_bits();
    let raw_exp = ((bits >> 52) & 0x7ff) as i32;
    let sign = bits & 0x8000_0000_0000_0000;
    let mantissa = bits & 0x000f_ffff_ffff_ffff;
    if raw_exp == 0 {
        let (m, e) = frexp(x * 2f64.powi(64));
        return (m, e - 64);
    }
    let m = f64::from_bits(sign | mantissa | 0x3fe0_0000_0000_0000);
    (m, raw_exp - 1022)
}

fn dl_mul(x: f64, y: f64) -> (f64, f64) {
    let z = x * y;
    (z, x.mul_add(y, -z))
}

fn dl_fast_sum(a: f64, b: f64) -> (f64, f64) {
    let x = a + b;
    (x, (a - x) + b)
}

fn vector_norm2(v0: f64, v1: f64, max: f64, found_nan: bool) -> f64 {
    if max.is_infinite() {
        return max;
    }
    if found_nan {
        return f64::NAN;
    }
    if max == 0.0 {
        return max;
    }
    let (_, max_e) = frexp(max);
    if max_e < -1023 {
        let tiny = f64::MIN_POSITIVE;
        return tiny * vector_norm2(v0 / tiny, v1 / tiny, max / tiny, found_nan);
    }
    let scale = 2f64.powi(-max_e);
    let mut csum = 1.0f64;
    let mut frac1 = 0.0f64;
    let mut frac2 = 0.0f64;
    for v in [v0, v1] {
        let x = v * scale;
        let (hi, lo) = dl_mul(x, x);
        let (sh, sl) = dl_fast_sum(csum, hi);
        csum = sh;
        frac1 += lo;
        frac2 += sl;
    }
    let mut h = (csum - 1.0 + (frac1 + frac2)).sqrt();
    let (ph, pl) = dl_mul(-h, h);
    let (sh, sl) = dl_fast_sum(csum, ph);
    csum = sh;
    frac1 += pl;
    frac2 += sl;
    let x = csum - 1.0 + (frac1 + frac2);
    h += x / (2.0 * h);
    h / scale
}

/// CPython 3.12+ float `sum()` semantics (Neumaier compensated summation).
fn compensated_sum(values: impl Iterator<Item = f64>) -> f64 {
    let mut total = 0.0f64;
    let mut compensation = 0.0f64;
    for value in values {
        let t = total + value;
        if total.abs() >= value.abs() {
            compensation += (total - t) + value;
        } else {
            compensation += (value - t) + total;
        }
        total = t;
    }
    total + compensation
}

#[pyfunction]
fn version() -> &'static str {
    "0.1.0"
}

#[pyfunction]
fn distance_py(a: &Bound<'_, PyAny>, b: &Bound<'_, PyAny>) -> PyResult<f64> {
    Ok(distance(as_pt(a)?, as_pt(b)?))
}

#[pyfunction]
fn length_py(points: &Bound<'_, PyAny>) -> PyResult<f64> {
    let pts = as_points(points)?;
    Ok(compensated_sum(pts.windows(2).map(|w| distance(w[0], w[1]))))
}

#[pyfunction]
fn unit_py(a: &Bound<'_, PyAny>, b: &Bound<'_, PyAny>) -> PyResult<Pt> {
    let (a, b) = (as_pt(a)?, as_pt(b)?);
    let (dx, dy) = (b.0 - a.0, b.1 - a.1);
    let d = cp_hypot2(dx, dy);
    Ok(if d > 1e-9 { (dx / d, dy / d) } else { (1.0, 0.0) })
}

#[pyfunction]
fn at_py(points: &Bound<'_, PyAny>, station: f64) -> PyResult<(Vec<f64>, Pt)> {
    let pts = as_points(points)?;
    if pts.len() < 2 {
        return Err(pyo3::exceptions::PyValueError::new_err("Path needs at least two points"));
    }
    let total = compensated_sum(pts.windows(2).map(|w| distance(w[0], w[1])));
    if !(-1e-7 <= station && station <= total + 1e-7) {
        return Err(pyo3::exceptions::PyValueError::new_err("Station outside path"));
    }
    let mut station = station.max(0.0).min(total);
    for w in pts.windows(2) {
        let (a, b) = (w[0], w[1]);
        let (dx, dy) = (b.0 - a.0, b.1 - a.1);
        let d = cp_hypot2(dx, dy);
        if d < 1e-9 {
            continue;
        }
        if station <= d + 1e-8 {
            let u = (dx / d, dy / d);
            return Ok((vec![a.0 + u.0 * station, a.1 + u.1 * station], u));
        }
        station -= d;
    }
    let (a, b) = (pts[pts.len() - 2], pts[pts.len() - 1]);
    let (dx, dy) = (b.0 - a.0, b.1 - a.1);
    let d = cp_hypot2(dx, dy);
    let u = if d > 1e-9 { (dx / d, dy / d) } else { (1.0, 0.0) };
    Ok((vec![b.0, b.1], u))
}

#[pyfunction]
fn project_py(points: &Bound<'_, PyAny>, p: &Bound<'_, PyAny>) -> PyResult<(f64, f64, Vec<f64>)> {
    let pts = as_points(points)?;
    let (px, py) = as_pt(p)?;
    let mut best = (f64::INFINITY, 0.0, Vec::new());
    let mut offset = 0.0f64;
    for w in pts.windows(2) {
        let (a, b) = (w[0], w[1]);
        let (dx, dy) = (b.0 - a.0, b.1 - a.1);
        let d = cp_hypot2(dx, dy);
        if d < 1e-9 {
            continue;
        }
        let (ux, uy) = (dx / d, dy / d);
        let t = (px - a.0) * ux + (py - a.1) * uy;
        let s = if t > d { d } else if t < 0.0 { 0.0 } else { t };
        let q = (a.0 + ux * s, a.1 + uy * s);
        let candidate = cp_hypot2(q.0 - px, q.1 - py);
        if candidate < best.0 {
            best = (candidate, offset + s, vec![q.0, q.1]);
        }
        offset += d;
    }
    Ok(best)
}

/// Batch `project` for many query points against one polyline: the shape the
/// Python pipeline actually uses in its inner loops.
#[pyfunction]
fn project_many(points: &Bound<'_, PyAny>, queries: &Bound<'_, PyAny>) -> PyResult<Vec<(f64, f64, Vec<f64>)>> {
    let pts = as_points(points)?;
    let queries = as_points(queries)?;
    let mut out = Vec::with_capacity(queries.len());
    for (px, py) in queries {
        let mut best = (f64::INFINITY, 0.0, Vec::new());
        let mut offset = 0.0f64;
        for w in pts.windows(2) {
            let (a, b) = (w[0], w[1]);
            let (dx, dy) = (b.0 - a.0, b.1 - a.1);
            let d = cp_hypot2(dx, dy);
            if d < 1e-9 {
                continue;
            }
            let (ux, uy) = (dx / d, dy / d);
            let t = (px - a.0) * ux + (py - a.1) * uy;
            let s = if t > d { d } else if t < 0.0 { 0.0 } else { t };
            let q = (a.0 + ux * s, a.1 + uy * s);
            let candidate = cp_hypot2(q.0 - px, q.1 - py);
            if candidate < best.0 {
                best = (candidate, offset + s, vec![q.0, q.1]);
            }
            offset += d;
        }
        out.push(best);
    }
    Ok(out)
}

mod clip;
mod cohere;
mod osnap;
mod geos;

/// Clip work zones against stand safety/bridge polygons: one coarse call, rayon inside.
#[pyfunction]
fn clip_work_zones_json(payload: &str) -> PyResult<String> {
    use serde_json::{Map, Value};
    let doc: Value = serde_json::from_str(payload)
        .map_err(|e| pyo3::exceptions::PyValueError::new_err(e.to_string()))?;
    let items: Vec<Map<String, Value>> = doc
        .get("items")
        .and_then(|v| v.as_array())
        .cloned()
        .unwrap_or_default()
        .into_iter()
        .filter_map(|v| v.as_object().cloned())
        .collect();
    let strings = |key: &str| -> Vec<Option<String>> {
        doc.get(key)
            .and_then(|v| v.as_array())
            .cloned()
            .unwrap_or_default()
            .into_iter()
            .map(|v| v.as_str().map(|s| s.to_string()))
            .collect()
    };
    let kinds = strings("kinds");
    let owners = strings("owners");
    let regions = |key: &str| -> Vec<clip::Region> {
        doc.get(key)
            .and_then(|v| v.as_array())
            .cloned()
            .unwrap_or_default()
            .into_iter()
            .map(|v| {
                let coords: Vec<[f64; 2]> = v
                    .get("coords")
                    .and_then(|c| c.as_array())
                    .map(|a| {
                        a.iter()
                            .filter_map(|p| {
                                let xy = p.as_array()?;
                                Some([xy.first()?.as_f64()?, xy.get(1)?.as_f64()?])
                            })
                            .collect()
                    })
                    .unwrap_or_default();
                let owner = v.get("owner").and_then(|o| o.as_str()).map(|s| s.to_string());
                clip::region(coords, owner)
            })
            .collect()
    };
    let safety = regions("safety");
    let bridges = regions("bridges");
    let out = clip::clip(&items, &kinds, &owners, &safety, &bridges);
    serde_json::to_string(&out).map_err(|e| pyo3::exceptions::PyValueError::new_err(e.to_string()))
}


/// Topological health of a set of polylines: near-miss vertices, worst gap,
/// duplicate consecutive vertices. Gates the "ACAD-style" closure invariant.
#[pyfunction]
fn validate_polylines_json(payload: &str) -> PyResult<String> {
    use serde_json::Value;
    let doc: Value = serde_json::from_str(payload)
        .map_err(|e| pyo3::exceptions::PyValueError::new_err(e.to_string()))?;
    let lines: Vec<Vec<[f64; 2]>> = doc
        .get("lines")
        .and_then(|v| v.as_array())
        .cloned()
        .unwrap_or_default()
        .into_iter()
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
    let report = cohere::validate(&lines);
    let out = serde_json::json!({
        "vertices": report.vertices,
        "near_miss": report.near_miss,
        "worst_gap": report.worst_gap,
        "duplicate_verts": report.duplicate_verts,
        "tol": cohere::TOL,
        "gap_tol": cohere::GAP_TOL,
    });
    Ok(out.to_string())
}


/// ACAD-style "endpoint onto line" join: returns corrected polylines plus stats.
#[pyfunction]
fn join_endpoints_json(payload: &str) -> PyResult<String> {
    use serde_json::Value;
    let doc: Value = serde_json::from_str(payload)
        .map_err(|e| pyo3::exceptions::PyValueError::new_err(e.to_string()))?;
    let gap_tol = doc.get("gap_tol").and_then(|v| v.as_f64()).unwrap_or(cohere::GAP_TOL);
    let mut lines: Vec<Vec<[f64; 2]>> = doc
        .get("lines")
        .and_then(|v| v.as_array())
        .cloned()
        .unwrap_or_default()
        .into_iter()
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
    let report = cohere::join_endpoints_to_lines(&mut lines, gap_tol);
    let out = serde_json::json!({
        "lines": lines,
        "endpoints_snapped": report.endpoints_snapped,
        "points_inserted": report.points_inserted,
        "lines_changed": report.lines_changed,
    });
    serde_json::to_string(&out).map_err(|e| pyo3::exceptions::PyValueError::new_err(e.to_string()))
}


/// Interactive object-snap engine (AutoCAD-style). Geometry is loaded once;
/// every query returns a candidate only — the caller decides whether the user's
/// pick lands on it. Priority: endpoint > intersection > midpoint > nearest.
#[pyclass]
struct SnapEngine {
    inner: osnap::SnapEngine,
}

#[pymethods]
impl SnapEngine {
    #[new]
    fn new(payload: &str) -> PyResult<Self> {
        osnap::SnapEngine::from_json(payload)
            .map(|inner| SnapEngine { inner })
            .ok_or_else(|| pyo3::exceptions::PyValueError::new_err("invalid osnap payload"))
    }

    /// Returns JSON: {"kind": ..., "x": ..., "y": ..., "distance": ...} or "null".
    fn query(&self, x: f64, y: f64, radius: f64) -> String {
        match self.inner.query([x, y], radius) {
            Some(hit) => serde_json::json!({
                "kind": hit.kind_name(),
                "x": hit.point[0],
                "y": hit.point[1],
                "distance": hit.distance,
            })
            .to_string(),
            None => "null".to_string(),
        }
    }
}

#[pymodule]
fn airport_core(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(version, module)?)?;
    module.add_function(wrap_pyfunction!(clip_work_zones_json, module)?)?;
    module.add_function(wrap_pyfunction!(validate_polylines_json, module)?)?;
    module.add_function(wrap_pyfunction!(join_endpoints_json, module)?)?;
    module.add_class::<SnapEngine>()?;
    module.add_function(wrap_pyfunction!(distance_py, module)?)?;
    module.add_function(wrap_pyfunction!(length_py, module)?)?;
    module.add_function(wrap_pyfunction!(unit_py, module)?)?;
    module.add_function(wrap_pyfunction!(at_py, module)?)?;
    module.add_function(wrap_pyfunction!(project_py, module)?)?;
    module.add_function(wrap_pyfunction!(project_many, module)?)?;
    Ok(())
}
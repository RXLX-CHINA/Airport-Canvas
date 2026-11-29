//! Rust port of `stand13.clip_work_zones_at_stands`.
//!
//! Coarse-grained boundary: the whole item list (plus precomputed mark kind /
//! owner per item, and the safety/bridge polygons) goes in once, the clipped
//! list comes out once. Work per item is independent, so rayon parallelises it.
//!
//! Operation order mirrors the Python version exactly (same GEOS calls, same
//! order) so results are bit-identical apart from int/float normalization.

use rayon::prelude::*;
use serde_json::{Map, Value};

use crate::cohere;
use crate::geos;

#[derive(Clone)]
pub struct Region {
    pub coords: Vec<[f64; 2]>,
    pub bbox: [f64; 4],
    pub owner: Option<String>,
}

pub fn region(coords: Vec<[f64; 2]>, owner: Option<String>) -> Region {
    let bbox = bbox_of(&coords);
    Region { coords, bbox, owner }
}

fn bbox_of(coords: &[[f64; 2]]) -> [f64; 4] {
    let mut b = [f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY];
    for p in coords {
        if p[0] < b[0] { b[0] = p[0]; }
        if p[1] < b[1] { b[1] = p[1]; }
        if p[0] > b[2] { b[2] = p[0]; }
        if p[1] > b[3] { b[3] = p[1]; }
    }
    b
}

fn bbox_overlap(a: &[f64; 4], b: &[f64; 4]) -> bool {
    a[0] <= b[2] && a[2] >= b[0] && a[1] <= b[3] && a[3] >= b[1]
}

fn points_of(value: Option<&Value>) -> Vec<[f64; 2]> {
    let Some(Value::Array(items)) = value else { return Vec::new() };
    items
        .iter()
        .filter_map(|p| match p {
            Value::Array(xy) if xy.len() >= 2 => {
                let x = xy[0].as_f64()?;
                let y = xy[1].as_f64()?;
                Some([x, y])
            }
            _ => None,
        })
        .collect()
}

fn num(value: Option<&Value>, default: f64) -> f64 {
    value.and_then(|v| v.as_f64()).unwrap_or(default)
}

pub fn clip(
    items: &[Map<String, Value>],
    kinds: &[Option<String>],
    owners: &[Option<String>],
    safety: &[Region],
    bridges: &[Region],
) -> Vec<Map<String, Value>> {
    geos::init();
    let mut verts: Vec<[f64; 2]> = Vec::new();
    for region in safety {
        verts.extend_from_slice(&region.coords);
    }
    for region in bridges {
        verts.extend_from_slice(&region.coords);
    }
    for item in items {
        verts.extend(points_of(item.get("points")));
    }
    let index = cohere::SnapIndex::build(verts);
    let parts: Vec<Vec<Map<String, Value>>> = items
        .par_iter()
        .enumerate()
        .map(|(i, item)| {
            one_item(
                item,
                kinds.get(i).and_then(|k| k.as_deref()),
                owners.get(i).and_then(|o| o.as_deref()),
                safety,
                bridges,
                &index,
            )
        })
        .collect();
    let mut out = Vec::with_capacity(items.len());
    for part in parts {
        out.extend(part);
    }
    out
}

fn one_item(
    item: &Map<String, Value>,
    kind: Option<&str>,
    owner: Option<&str>,
    safety: &[Region],
    bridges: &[Region],
    index: &cohere::SnapIndex,
) -> Vec<Map<String, Value>> {
    let is_bridge = matches!(kind, Some("BRIDGE_AREA") | Some("BRIDGE_COMPOSITE"));
    let is_wait = matches!(kind, Some("WORK_WAIT") | Some("TEMP_WAIT"));
    let bridge_home = item.get("bridge_home").and_then(|v| v.as_bool()).unwrap_or(false);
    if (!is_bridge && !is_wait) || bridge_home {
        return vec![item.clone()];
    }
    let itype = item.get("type").and_then(|v| v.as_str()).unwrap_or("");
    let points = points_of(item.get("points"));
    if points.is_empty() {
        return vec![item.clone()];
    }

    let (geom_points, is_text, margin) = if itype == "text" {
        let (x, y) = (points[0][0], points[0][1]);
        let height = num(item.get("size"), 1.0);
        let half_width = item
            .get("text_width")
            .and_then(|v| v.as_f64())
            .unwrap_or_else(|| {
                let chars = item.get("text").and_then(|v| v.as_str()).map(|s| s.chars().count()).unwrap_or(0);
                chars as f64 * height
            })
            / 2.0;
        let rect = vec![
            [x - half_width, y - height / 2.0],
            [x + half_width, y - height / 2.0],
            [x + half_width, y + height / 2.0],
            [x - half_width, y + height / 2.0],
        ];
        (rect, true, 0.0f64)
    } else {
        let mut path = points.clone();
        if itype == "polygon" {
            if let Some(first) = points.first().copied() {
                path.push(first);
            }
        }
        let margin = num(item.get("width"), 0.1) / 2.0;
        (path, false, margin)
    };

    let geometry = if is_text {
        geos::polygon(&geom_points)
    } else {
        geos::line_string(&geom_points)
    };
    let Some(geometry) = geometry else { return vec![item.clone()] };

    let mut query = bbox_of(&geom_points);
    if margin != 0.0 {
        query = [query[0] - margin, query[1] - margin, query[2] + margin, query[3] + margin];
    }

    let mut blockers: Vec<geos::Owned> = Vec::new();
    for region in safety {
        if !bbox_overlap(&region.bbox, &query) {
            continue;
        }
        if is_bridge && owner.is_some() && region.owner.as_deref() == owner {
            continue;
        }
        if let Some(g) = geos::polygon(&region.coords) {
            blockers.push(g);
        }
    }
    if !is_bridge {
        for region in bridges {
            if !bbox_overlap(&region.bbox, &query) {
                continue;
            }
            if let Some(g) = geos::polygon(&region.coords) {
                blockers.push(g);
            }
        }
    }
    if blockers.is_empty() {
        return vec![item.clone()];
    }

    let Some(mask) = geos::unary_union_owned(blockers) else { return vec![item.clone()] };
    let mask = if margin != 0.0 {
        match geos::buffer(mask.0, margin) {
            Some(b) => b,
            None => return vec![item.clone()],
        }
    } else {
        mask
    };

    if !geos::intersects(geometry.0, mask.0) {
        return vec![item.clone()];
    }
    if is_text {
        return Vec::new();
    }
    let Some(diff) = geos::difference(geometry.0, mask.0) else { return vec![item.clone()] };
    let parts = geos::line_parts(diff.0);
    let mut out = Vec::with_capacity(parts.len());
    for part in parts {
        if part.len() < 2 {
            continue;
        }
        let (snapped, _moved) = index.snap_polyline(&part);
        let mut coords = snapped;
        index.close_ends(&mut coords);
        let station = match geos::point(coords[0]) {
            Some(p) => geos::project(geometry.0, p.0),
            None => continue,
        };
        let mut map = item.clone();
        map.insert("type".into(), Value::String("line".into()));
        map.insert(
            "points".into(),
            Value::Array(coords.iter().map(|p| Value::Array(vec![num_json(p[0]), num_json(p[1])])).collect()),
        );
        map.insert("fill".into(), Value::Null);
        let base = num(item.get("dash_offset"), 0.0);
        map.insert("dash_offset".into(), num_json(base + station));
        out.push(map);
    }
    out
}

fn num_json(x: f64) -> Value {
    Value::from(x)
}

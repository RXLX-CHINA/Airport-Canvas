//! Minimal but complete GEOS C-API surface needed by the clipping stage.
//! We call the *same* GEOS build shapely ships, so boolean results are identical.

use std::os::raw::{c_char, c_int, c_uint, c_void};

pub type Geom = *mut c_void;
pub type CoordSeq = *mut c_void;

pub const GEOM_LINESTRING: c_int = 1;
pub const GEOM_LINEARRING: c_int = 2;
pub const GEOM_POLYGON: c_int = 3;
pub const GEOM_MULTILINESTRING: c_int = 5;
pub const GEOM_GEOMETRYCOLLECTION: c_int = 7;

extern "C" {
    pub fn initGEOS(notice: *const c_void, error: *const c_void);
    pub fn GEOSCoordSeq_create(size: c_uint, dims: c_uint) -> CoordSeq;
    pub fn GEOSCoordSeq_setXY(s: CoordSeq, idx: c_uint, x: f64, y: f64) -> c_int;
    pub fn GEOSGeom_createLinearRing(s: CoordSeq) -> Geom;
    pub fn GEOSGeom_createLineString(s: CoordSeq) -> Geom;
    pub fn GEOSGeom_createPoint(s: CoordSeq) -> Geom;
    pub fn GEOSMakeValid(g: Geom) -> Geom;
    pub fn GEOSGeom_createPolygon(shell: Geom, holes: *mut Geom, nholes: c_uint) -> Geom;
    pub fn GEOSGeom_createCollection(t: c_int, geoms: *mut Geom, n: c_uint) -> Geom;
    pub fn GEOSUnaryUnion(g: Geom) -> Geom;
    pub fn GEOSBuffer(g: Geom, width: f64, quadsegs: c_int) -> Geom;
    pub fn GEOSDifference(a: Geom, b: Geom) -> Geom;
    pub fn GEOSIntersects(a: Geom, b: Geom) -> c_char;
    pub fn GEOSProject(line: Geom, point: Geom) -> f64;
    pub fn GEOSGeom_destroy(g: Geom);
    pub fn GEOSGetNumGeometries(g: Geom) -> c_int;
    pub fn GEOSGetGeometryN(g: Geom, n: c_int) -> *const c_void;
    pub fn GEOSGeomTypeId(g: Geom) -> c_int;
    pub fn GEOSGeom_getCoordSeq(g: Geom) -> *const CoordSeq;
    pub fn GEOSCoordSeq_getSize(s: *const CoordSeq, size: *mut c_uint) -> c_int;
    pub fn GEOSCoordSeq_getXY(s: *const CoordSeq, idx: c_uint, x: *mut f64, y: *mut f64) -> c_int;
}

/// RAII wrapper so every temporary geometry is destroyed exactly once.
pub struct Owned(pub Geom);

impl Drop for Owned {
    fn drop(&mut self) {
        if !self.0.is_null() {
            unsafe { GEOSGeom_destroy(self.0) };
        }
    }
}

pub fn init() {
    use std::sync::Once;
    static ONCE: Once = Once::new();
    ONCE.call_once(|| unsafe { initGEOS(std::ptr::null(), std::ptr::null()) });
}

pub fn seq(points: &[[f64; 2]], close: bool) -> Option<CoordSeq> {
    if points.is_empty() {
        return None;
    }
    let n = if close { points.len() + 1 } else { points.len() };
    unsafe {
        let s = GEOSCoordSeq_create(n as c_uint, 2);
        if s.is_null() {
            return None;
        }
        for (i, p) in points.iter().enumerate() {
            GEOSCoordSeq_setXY(s, i as c_uint, p[0], p[1]);
        }
        if close {
            let f = points[0];
            GEOSCoordSeq_setXY(s, (n - 1) as c_uint, f[0], f[1]);
        }
        Some(s)
    }
}

/// shapely's `Polygon(points)` semantics: ring auto-closed.
pub fn polygon(points: &[[f64; 2]]) -> Option<Owned> {
    let s = seq(points, true)?;
    unsafe {
        let ring = GEOSGeom_createLinearRing(s);
        if ring.is_null() {
            return None;
        }
        let p = GEOSGeom_createPolygon(ring, std::ptr::null_mut(), 0);
        if p.is_null() {
            return None;
        }
        let valid = GEOSMakeValid(p);
        if valid.is_null() {
            Some(Owned(p))
        } else {
            GEOSGeom_destroy(p);
            Some(Owned(valid))
        }
    }
}

pub fn line_string(points: &[[f64; 2]]) -> Option<Owned> {
    let s = seq(points, false)?;
    unsafe {
        let g = GEOSGeom_createLineString(s);
        if g.is_null() {
            None
        } else {
            Some(Owned(g))
        }
    }
}

pub fn point(p: [f64; 2]) -> Option<Owned> {
    let s = seq(&[p], false)?;
    unsafe {
        let g = GEOSGeom_createPoint(s);
        if g.is_null() { None } else { Some(Owned(g)) }
    }
}

pub fn unary_union_owned(mut geoms: Vec<Owned>) -> Option<Owned> {
    if geoms.is_empty() { return None; }
    if geoms.len() == 1 { return geoms.pop(); }
    let mut raw: Vec<Geom> = geoms.iter().map(|g| g.0).collect();
    for g in geoms.drain(..) { std::mem::forget(g); }
    unsafe {
        let coll = GEOSGeom_createCollection(GEOM_GEOMETRYCOLLECTION, raw.as_mut_ptr(), raw.len() as c_uint);
        if coll.is_null() { return None; }
        let owned = Owned(coll);
        let u = GEOSUnaryUnion(owned.0);
        if u.is_null() { None } else { Some(Owned(u)) }
    }
}

pub fn buffer(g: Geom, width: f64) -> Option<Owned> {
    unsafe {
        let b = GEOSBuffer(g, width, 8);
        if b.is_null() {
            None
        } else {
            Some(Owned(b))
        }
    }
}

pub fn difference(a: Geom, b: Geom) -> Option<Owned> {
    unsafe {
        let d = GEOSDifference(a, b);
        if d.is_null() {
            None
        } else {
            Some(Owned(d))
        }
    }
}

pub fn intersects(a: Geom, b: Geom) -> bool {
    unsafe { GEOSIntersects(a, b) != 0 }
}

pub fn project(line: Geom, pt: Geom) -> f64 {
    unsafe { GEOSProject(line, pt) }
}

pub fn coords(g: Geom) -> Vec<[f64; 2]> {
    unsafe {
        let s = GEOSGeom_getCoordSeq(g);
        if s.is_null() {
            return Vec::new();
        }
        let mut n: c_uint = 0;
        if GEOSCoordSeq_getSize(s, &mut n) == 0 {
            return Vec::new();
        }
        let mut out = Vec::with_capacity(n as usize);
        for i in 0..n {
            let (mut x, mut y) = (0.0f64, 0.0f64);
            GEOSCoordSeq_getXY(s, i, &mut x, &mut y);
            out.push([x, y]);
        }
        out
    }
}

/// shapely `lines(geom)`: every LineString component, in GEOS order.
pub fn line_parts(g: Geom) -> Vec<Vec<[f64; 2]>> {
    let mut out = Vec::new();
    collect_lines(g, &mut out);
    out
}

fn collect_lines(g: Geom, out: &mut Vec<Vec<[f64; 2]>>) {
    unsafe {
        let t = GEOSGeomTypeId(g);
        match t {
            GEOM_LINESTRING | GEOM_LINEARRING => {
                let c = coords(g);
                if c.len() >= 2 {
                    out.push(c);
                }
            }
            GEOM_MULTILINESTRING | GEOM_GEOMETRYCOLLECTION => {
                let n = GEOSGetNumGeometries(g);
                for i in 0..n {
                    let child = GEOSGetGeometryN(g, i) as Geom;
                    collect_lines(child, out);
                }
            }
            _ => {}
        }
    }
}
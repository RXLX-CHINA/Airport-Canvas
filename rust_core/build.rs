fn main() {
    // Link against the GEOS C library shipped with shapely (same version as
    // Python uses), via an import library generated from geos_c.def.
    let dir = std::env::var("CARGO_MANIFEST_DIR").expect("CARGO_MANIFEST_DIR");
    println!("cargo:rustc-link-search=native={}", dir);
    println!("cargo:rustc-link-lib=dylib=geos_c");
    println!("cargo:rerun-if-changed=geos_c.def");
}
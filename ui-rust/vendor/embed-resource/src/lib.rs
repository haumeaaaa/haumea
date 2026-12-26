//! No-op replacement for the `embed-resource` build dependency of `gpui`.
//!
//! The real crate locates `rc.exe` through `vswhom`, which needs a C++ compiler
//! and the Visual Studio toolchain. Neither exists on this machine (the build
//! links with rust-lld and stub CRT objects), and gpui only uses this to embed
//! an application manifest. Every entry point here accepts the same arguments
//! as the real crate and succeeds without touching the filesystem.

use std::ffi::OsStr;
use std::path::Path;

#[derive(Debug, Clone, Copy)]
pub struct CompilationResult;

impl CompilationResult {
    pub fn manifest_required(self) -> Result<(), CompilationResult> {
        Ok(())
    }
}

pub struct ParamsIncludeDirs<Is: AsRef<OsStr>, Ii: IntoIterator<Item = Is>>(pub Ii);

pub fn compile<T: AsRef<Path>, P>(_resource: T, _parameters: P) -> CompilationResult {
    CompilationResult
}

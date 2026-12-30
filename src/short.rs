//! Texts of up to eight characters, like the code of an aircraft or a flight number. They need no memory of their own.

use std::fmt;

#[derive(Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord, Default)]
pub struct Short([u8; 8]);

impl Short {
    /// The text without spaces around it, or None when it is longer or has unusual characters.
    pub fn new(text: &str) -> Option<Short> {
        let text = text.trim().as_bytes();
        if text.len() > 8 || !text.iter().all(|c| (b' '..=b'~').contains(c)) {
            return None;
        }
        let mut short = [0; 8];
        short[..text.len()].copy_from_slice(text);
        Some(Short(short))
    }

    pub fn as_str(&self) -> &str {
        let end = self.0.iter().position(|&c| c == 0).unwrap_or(8);
        std::str::from_utf8(&self.0[..end]).unwrap_or("")
    }

    pub fn is_empty(&self) -> bool {
        self.0[0] == 0
    }

    /// The text, or None when it is empty.
    pub fn some(&self) -> Option<&str> {
        (!self.is_empty()).then(|| self.as_str())
    }
}

impl fmt::Display for Short {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

impl fmt::Debug for Short {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        write!(f, "{:?}", self.as_str())
    }
}

//! Ownership, borrowing, `Cow<'a, str>` zero-allocation fast paths, and `Pin`.

use std::borrow::Cow;
use std::marker::PhantomPinned;
use std::pin::Pin;

/// Splits `"key=value"` into borrowed slices tied to `input`'s lifetime without allocating.
///
/// Returns `None` if `=` is absent or the key is empty after trimming.
pub fn split_key_value(input: &str) -> Option<(&str, &str)> {
    let (raw_key, raw_val) = input.split_once('=')?;
    let key = raw_key.trim();
    if key.is_empty() {
        return None;
    }
    Some((key, raw_val.trim()))
}

/// Normalizes ASCII tabs/newlines to single spaces, borrowing `input` without allocation
/// whenever it is already normalized.
pub fn normalize_inline(input: &str) -> Cow<'_, str> {
    if !input
        .bytes()
        .any(|b| b == b'\t' || b == b'\n' || b == b'\r')
    {
        return Cow::Borrowed(input);
    }
    let normalized = input
        .chars()
        .map(|c| match c {
            '\t' | '\n' | '\r' => ' ',
            other => other,
        })
        .collect();
    Cow::Owned(normalized)
}

/// A heap-pinned `!Unpin` record demonstrating how `Pin<Box<T>>` stabilizes an object's
/// memory address across moves of the outer handle.
pub struct PinnedRecord {
    label: String,
    _pinned: PhantomPinned,
}

impl PinnedRecord {
    /// Allocates and pins a new `PinnedRecord` on the heap.
    pub fn new(label: impl Into<String>) -> Pin<Box<Self>> {
        Box::pin(Self {
            label: label.into(),
            _pinned: PhantomPinned,
        })
    }

    /// Returns the immutable label stored inside the pinned record.
    pub fn label(self: Pin<&Self>) -> &str {
        &self.get_ref().label
    }

    /// Returns the stable heap address of the pinned record.
    pub fn addr(self: Pin<&Self>) -> usize {
        std::ptr::from_ref(self.get_ref()) as usize
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn split_key_value_borrows_slices() {
        assert_eq!(
            split_key_value(" mode = release "),
            Some(("mode", "release"))
        );
        assert_eq!(split_key_value("=missing_key"), None);
        assert_eq!(split_key_value("no_equals"), None);
    }

    #[test]
    fn cow_avoids_allocation_on_clean_input() {
        let clean = normalize_inline("already clean");
        assert!(matches!(clean, Cow::Borrowed("already clean")));

        let dirty = normalize_inline("line1\n\tline2");
        assert!(matches!(dirty, Cow::Owned(_)));
        assert_eq!(dirty.as_ref(), "line1  line2");
    }

    #[test]
    fn pinned_box_keeps_stable_address_when_moved() {
        let record = PinnedRecord::new("stable-node");
        let addr_before = record.as_ref().addr();
        let moved = record;
        assert_eq!(moved.as_ref().addr(), addr_before);
        assert_eq!(moved.as_ref().label(), "stable-node");
    }
}

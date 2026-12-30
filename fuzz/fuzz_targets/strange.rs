//! cargo fuzz run strange   Everything in My Sky that reads data from outside gets strange texts, see src/strange.rs.
#![no_main]

use libfuzzer_sys::fuzz_target;

fuzz_target!(|bytes: &[u8]| my_sky::strange::read(bytes));

//! Connections to outside services. Only this folder knows their formats and addresses;
//! everything it returns is in the core's own types.

mod decode;
pub mod fixtures;
pub mod mta;
pub mod postgres;

/// The types build.rs generated from gtfs-realtime.proto.
#[allow(clippy::all, dead_code)] // generated, and we only use part of it
mod gtfsrt {
    include!(concat!(env!("OUT_DIR"), "/transit_realtime.rs"));
}

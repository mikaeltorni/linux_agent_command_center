//! Index the public tag fields of a notes snapshot without receiving note bodies.
use crate::pytext::strip;
use std::collections::{HashMap, HashSet};

/// Resolve assigned tags in collection order, keeping the first occurrence of each note.
/// Parameters: catalog - tag identifiers and names; notes - note identifiers and assigned tag identifiers.
/// Returns: tagged note identifiers mapped to their ordered display names.
pub fn index(
    catalog: Vec<(String, String)>,
    notes: Vec<(String, Vec<String>)>,
) -> HashMap<String, Vec<String>> {
    eprintln!("catalog=<private> notes=<private>");
    let labels: HashMap<_, _> = catalog
        .iter()
        .map(|(key, name)| (strip(key), strip(name)))
        .filter(|(key, name)| !key.is_empty() && !name.is_empty())
        .collect();
    let mut seen = HashSet::new();
    let mut result = HashMap::new();
    for (id, assigned) in &notes {
        let id = strip(id);
        if id.is_empty() || !seen.insert(id) {
            continue;
        }
        let mut unique = HashSet::new();
        let names: Vec<_> = assigned
            .iter()
            .map(|key| strip(key))
            .filter(|key| unique.insert(*key))
            .filter_map(|key| labels.get(key).map(|name| name.to_string()))
            .collect();
        if !names.is_empty() {
            result.insert(id.to_owned(), names);
        }
    }
    eprintln!("result=<private tag index>");
    result
}

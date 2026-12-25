//! Reads the fields of one protobuf message without its schema.

/// One field value.
pub enum Field<'a> {
    /// A number.
    Number(u64),
    /// Text, bytes or an inner message.
    Bytes(&'a [u8]),
}

/// The fields of a message, in their order.
#[derive(Default)]
pub struct Message<'a>(Vec<(u64, Field<'a>)>);

impl<'a> Message<'a> {
    /// Read a message.
    ///
    /// Parameters: data - encoded message.
    /// Returns: its fields; none when the data is damaged.
    pub fn read(data: &'a [u8]) -> Self {
        Self(fields(data).unwrap_or_default())
    }

    /// Read the byte values of a field.
    ///
    /// Parameters: number - field number.
    /// Returns: its values.
    pub fn bytes(&self, number: u64) -> impl DoubleEndedIterator<Item = &'a [u8]> + '_ {
        self.0.iter().filter_map(move |(key, value)| match value {
            Field::Bytes(bytes) if *key == number => Some(*bytes),
            _ => None,
        })
    }

    /// Read a number.
    ///
    /// Parameters: number - field number.
    /// Returns: the last value, zero when absent.
    pub fn number(&self, number: u64) -> i64 {
        let last = self.0.iter().rev().find_map(|(key, value)| match value {
            Field::Number(count) if *key == number => Some(*count),
            _ => None,
        });
        last.and_then(|count| i64::try_from(count).ok()).unwrap_or(0)
    }
}

/// Split a message into its fields.
///
/// Parameters: data - encoded message.
/// Returns: numbers and byte values, or None when the data is damaged.
fn fields(mut data: &[u8]) -> Option<Vec<(u64, Field<'_>)>> {
    let mut found = Vec::new();
    while !data.is_empty() {
        let key = varint(&mut data)?;
        let size = match key & 7 {
            0 => {
                found.push((key >> 3, Field::Number(varint(&mut data)?)));
                continue;
            }
            1 => 8,
            2 => usize::try_from(varint(&mut data)?).ok()?,
            5 => 4,
            _ => return None,
        };
        let (value, rest) = data.split_at_checked(size)?;
        if key & 7 == 2 {
            found.push((key >> 3, Field::Bytes(value)));
        }
        data = rest;
    }
    Some(found)
}

/// Take a variable-length number.
///
/// Parameters: data - text; the number is removed from it.
/// Returns: the number, or None at the end of the data.
fn varint(data: &mut &[u8]) -> Option<u64> {
    let mut value = 0;
    for shift in (0..).step_by(7) {
        let (byte, rest) = data.split_first()?;
        *data = rest;
        value |= u64::from(byte & 0x7F).checked_shl(shift).unwrap_or(0);
        if byte & 0x80 == 0 {
            break;
        }
    }
    Some(value)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Numbers, texts and skipped fields are told apart, and damage gives nothing.
    ///
    /// Parameters: none.
    /// Returns: nothing.
    #[test]
    fn reads_fields() {
        let data = [0x08, 0xAC, 0x02, 0x12, 2, b'h', b'i', 0x1D, 1, 2, 3, 4, 0x08, 7];
        let message = Message::read(&data);
        assert_eq!((message.number(1), message.number(2), message.number(3)), (7, 0, 0));
        assert_eq!(message.bytes(2).collect::<Vec<_>>(), [b"hi"]);
        for damaged in [&data[..5], &[0x08][..], &[0x0B, 1][..]] {
            assert!(Message::read(damaged).0.is_empty());
        }
    }
}

//! Transfer one native goal using a read snapshot and an independent destination transaction.
use rusqlite::{params_from_iter, types::Value, Connection, OpenFlags, TransactionBehavior};
use std::path::Path;

type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;
const TABLES: [&str; 3] = [
    "_sqlx_migrations",
    "thread_goals",
    "thread_goal_continuation_deferrals",
];

/// Read typed SQLite values, preserving binary migration checksums and null budgets.
/// Parameters: db - open database; sql - fixed query; args - bound text parameters.
/// Returns: query rows or a database error.
fn read(db: &Connection, sql: &str, args: &[&str]) -> Result<Vec<Vec<Value>>> {
    eprintln!("db=<connection> sql={sql} args=<redacted>");
    let mut statement = db.prepare(sql)?;
    let count = statement.column_count();
    let result = statement
        .query_map(params_from_iter(args), |row| {
            (0..count)
                .map(|i| row.get(i))
                .collect::<rusqlite::Result<Vec<Value>>>()
        })?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    eprintln!("result=<redacted sqlite rows>");
    Ok(result)
}

/// Insert a complete row after the destination schema has been checked.
/// Parameters: db - destination transaction; table - internal table name; row - values in schema order.
/// Returns: None or the insertion error.
fn insert(db: &Connection, table: &str, row: &[Value]) -> Result<()> {
    eprintln!("db=<connection> table={table} row=<redacted>");
    let placeholders = vec!["?"; row.len()].join(",");
    db.execute(
        &format!("INSERT INTO {table} VALUES ({placeholders})"),
        params_from_iter(row),
    )?;
    eprintln!("None");
    Ok(())
}

/// Initialize only the native goal tables and their migration history.
/// Parameters: source - read snapshot; target - new destination transaction.
/// Returns: None or a schema or migration error.
fn initialize(source: &Connection, target: &Connection) -> Result<()> {
    eprintln!("source=<connection> target=<connection>");
    for table in TABLES {
        let definitions = read(
            source,
            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
            &[table],
        )?;
        if let Some(Value::Text(ddl)) = definitions.first().and_then(|row| row.first()) {
            target.execute(ddl, [])?;
            if table == "_sqlx_migrations" {
                for row in read(source, "SELECT * FROM _sqlx_migrations", &[])? {
                    insert(target, table, &row)?;
                }
            }
        }
    }
    eprintln!("None");
    Ok(())
}

/// Require identical columns before changing an existing account's goal state.
/// Parameters: source - source snapshot; target - destination transaction.
/// Returns: whether both databases support continuation deferrals.
fn require_schema(source: &Connection, target: &Connection) -> Result<bool> {
    eprintln!("source=<connection> target=<connection>");
    let mut deferrals = false;
    for table in TABLES {
        let sql = format!("PRAGMA table_info({table})");
        let columns = read(source, &sql, &[])?;
        if columns != read(target, &sql, &[])? || (table == "thread_goals" && columns.is_empty()) {
            return Err(
                "incompatible native Codex goal databases; update both accounts before switching"
                    .into(),
            );
        }
        if table == "thread_goal_continuation_deferrals" {
            deferrals = !columns.is_empty();
        }
    }
    eprintln!("{deferrals}");
    Ok(deferrals)
}

/// Replace the target thread with the source snapshot, including an authoritative deletion.
/// Parameters: source_home - current account; target_home - selected account; thread - exact conversation.
/// Returns: None after commit or an error with the destination transaction rolled back.
pub(super) fn transfer(source_home: &Path, target_home: &Path, thread: &str) -> Result<()> {
    eprintln!("source_home={source_home:?} target_home={target_home:?} thread=<redacted>");
    let source_path = source_home.join("goals_1.sqlite");
    let target_path = target_home.join("goals_1.sqlite");
    let source = if source_path.try_exists()? {
        let db = Connection::open_with_flags(source_path, OpenFlags::SQLITE_OPEN_READ_ONLY)?;
        db.execute_batch("BEGIN")?;
        Some(db)
    } else {
        None
    };
    let goals = if let Some(db) = &source {
        read(
            db,
            "SELECT * FROM thread_goals WHERE thread_id=?",
            &[thread],
        )?
    } else {
        Vec::new()
    };
    let fresh = !target_path.try_exists()?;
    if fresh && goals.is_empty() {
        eprintln!("None");
        return Ok(());
    }
    let mut target = Connection::open(target_path)?;
    target.pragma_update(None, "foreign_keys", true)?;
    let tx = target.transaction_with_behavior(TransactionBehavior::Immediate)?;
    let deferrals = if let Some(db) = &source {
        if fresh {
            initialize(db, &tx)?;
        }
        require_schema(db, &tx)?
    } else {
        true
    };
    if deferrals {
        tx.execute(
            "DELETE FROM thread_goal_continuation_deferrals WHERE thread_id=?",
            [thread],
        )?;
    }
    tx.execute("DELETE FROM thread_goals WHERE thread_id=?", [thread])?;
    if let (Some(db), Some(goal)) = (&source, goals.first()) {
        insert(&tx, "thread_goals", goal)?;
        if deferrals {
            for row in read(
                db,
                "SELECT * FROM thread_goal_continuation_deferrals WHERE thread_id=?",
                &[thread],
            )? {
                insert(&tx, "thread_goal_continuation_deferrals", &row)?;
            }
        }
    }
    tx.commit()?;
    eprintln!("None");
    Ok(())
}

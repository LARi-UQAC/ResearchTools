// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
// SPDX-FileContributor: Martin J.-D. Otis
// Created: 2026-12-29

//! `robot_core --config FILE --final-time SECONDS`: the trajectory on stdout, or one line on stderr and exit code 2.
use robot_core::{planner::plan_path, trajectory::build_trajectory, world};

/// Reads the options and builds the trajectory. Output: JSON text. Error: one line for the user.
fn run(args: &[String]) -> Result<String, String> {
    let (mut file, mut time) = (None, None);
    for pair in args.chunks(2) {
        match pair {
            [name, value] if name == "--config" => file = Some(value),
            [name, value] if name == "--final-time" => time = Some(value),
            _ => return Err(format!("unknown or incomplete option {}", pair[0])),
        }
    }
    let (file, time) = (file.ok_or("--config is missing")?, time.ok_or("--final-time is missing")?);
    let text = std::fs::read_to_string(file).map_err(|e| format!("{file}: {e}"))?;
    let config = serde_json::from_str(&text).map_err(|e| format!("{file}: {e}"))?;
    let total: f64 = time.parse().map_err(|_| format!("--final-time: {time} is not a number"))?;
    let map = world::World::from_config(&config)?;
    let path = plan_path(&map, world::cell(&config, "start.cell")?, world::cell(&config, "goal.cell")?)?;
    Ok(build_trajectory(&map, &config, &path, total)?.to_string())
}

fn main() {
    match run(&std::env::args().skip(1).collect::<Vec<_>>()) {
        Ok(text) => println!("{text}"),
        Err(message) => {
            eprintln!("{}", message.replace(['\r', '\n'], " "));
            std::process::exit(2);
        }
    }
}

use std::collections::HashMap;

use serde::Serialize;

use crate::instance::Problem;
use crate::route::{audit_route, best_lunch, load_span, route_span};

/// Cost split into its model parts.
#[derive(Serialize, Clone, Copy, Default)]
pub struct CostParts {
    pub drop: i64,
    pub fixed: i64,
    pub distance: i64,
    pub zone: i64,
    pub urgent: i64,
    pub stability: i64,
    pub returns: i64,
    pub span: i64,
    #[serde(skip_serializing_if = "is_zero")]
    pub first_visit: i64,
    pub total: i64,
}

fn is_zero(value: &i64) -> bool {
    *value == 0
}

/// Cost, violations and counters of an assignment.
#[derive(Serialize)]
pub struct Evaluation {
    pub feasible: bool,
    pub violations: Vec<String>,
    pub cost: CostParts,
    pub assigned: usize,
    pub vehicles_used: usize,
}

/// Evaluates routes exactly as the Python cost model does; each route comes with its lunch position.
pub fn evaluate_routes(
    problem: &Problem,
    routes: &[Vec<usize>],
    lunches: &[Option<usize>],
    mut violations: Vec<String>,
) -> Evaluation {
    let mut parts = CostParts::default();
    let pinned = problem
        .vehicles
        .iter()
        .filter(|vehicle| vehicle.first.is_some())
        .count();
    let mut seen = vec![0usize; problem.orders.len()];
    let mut vehicles_used = 0;
    let mut loads = Vec::new();
    for (vehicle, route) in routes.iter().enumerate() {
        let Some(span) = route_span(problem, vehicle, route) else {
            continue;
        };
        loads.push(span);
        vehicles_used += 1;
        if route.is_empty() {
            continue;
        }
        let data = &problem.vehicles[vehicle];
        if data.first.is_some() {
            parts.first_visit += data.fixed_cost;
        } else {
            parts.fixed += data.fixed_cost;
        }
        let audit = audit_route(problem, vehicle, route, lunches[vehicle]);
        parts.distance += audit.distance;
        parts.zone += audit.zone;
        parts.urgent = parts.urgent.saturating_add(audit.urgent);
        parts.stability += audit.stability;
        parts.returns += audit.returns;
        violations.extend(audit.violations);
        for &order in route {
            seen[order] += 1;
        }
    }
    for (index, order) in problem.orders.iter().enumerate() {
        if seen[index] == 0 {
            parts.drop += order.penalty;
        }
        if seen[index] > 1 {
            violations.push(format!("{} is assigned more than once", order.id));
        }
    }
    parts.span = problem
        .span_weight
        .saturating_mul(load_span(loads.into_iter()));
    parts.first_visit += problem.pinned_cost;
    parts.total = [
        parts.first_visit,
        parts.drop,
        parts.fixed,
        parts.distance,
        parts.zone,
        parts.urgent,
        parts.stability,
        parts.returns,
        parts.span,
    ]
    .into_iter()
    .fold(0, i64::saturating_add);
    Evaluation {
        feasible: violations.is_empty(),
        violations,
        cost: parts,
        assigned: seen.iter().filter(|&&count| count > 0).count() + pinned,
        vehicles_used,
    }
}

/// Evaluates an assignment keyed by original ids.
pub fn evaluate_assignment(
    problem: &Problem,
    assignment: &HashMap<String, Vec<String>>,
) -> Evaluation {
    let order_index: HashMap<&str, usize> = problem
        .orders
        .iter()
        .enumerate()
        .map(|(index, order)| (order.id.as_str(), index))
        .collect();
    let mut violations = Vec::new();
    let mut routes = vec![Vec::new(); problem.vehicles.len()];
    let mut placed = vec![false; problem.orders.len()];
    for (engineer, ids) in assignment {
        let Some(vehicle) = problem
            .vehicles
            .iter()
            .position(|vehicle| vehicle.id == *engineer)
        else {
            violations.push(format!("unknown engineer {engineer}"));
            continue;
        };
        let pinned = problem.vehicles[vehicle]
            .first
            .map(|order| problem.orders[order].id.as_str());
        let mut ids = ids.iter().map(String::as_str).peekable();
        if let Some(first) = pinned {
            if ids.next_if_eq(&first).is_none() {
                violations.push(format!("{first} must open the route of {engineer}"));
            }
        }
        for id in ids {
            match order_index.get(id) {
                Some(&order) if placed[order] => {
                    violations.push(format!("{id} is assigned more than once"));
                }
                Some(&order) => {
                    placed[order] = true;
                    routes[vehicle].push(order);
                }
                None => violations.push(format!("unknown order {id}")),
            }
        }
    }
    let lunches: Vec<Option<usize>> = routes
        .iter()
        .enumerate()
        .map(
            |(vehicle, route)| match best_lunch(problem, vehicle, route) {
                Some((_, lunch_at)) => lunch_at,
                None => problem.vehicles[vehicle].lunch.map(|_| route.len()),
            },
        )
        .collect();
    evaluate_routes(problem, &routes, &lunches, violations)
}

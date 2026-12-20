use crate::instance::{Early, Lunch, Problem, Spot, Vehicle, MAX_KINDS};
use crate::meter::{Table, COST, TIME};
use crate::route::{best_lunch, load_span, route_span};

pub const NO_VEHICLE: u16 = u16::MAX;

const NO_LUNCH: usize = usize::MAX;
const STAMP_MIX: u64 = 0x9E37_79B9_7F4A_7C15;

fn mix_stamp(stamp: u64, value: u64) -> u64 {
    let mixed = (stamp ^ value).wrapping_mul(STAMP_MIX);
    mixed ^ (mixed >> 29)
}

/// Earliest begin of a visit after a leg; with lunch the break is taken on this leg.
#[inline(always)]
fn reach(clock: i32, travel: i32, tw_start: i32, lunch: Option<&Lunch>) -> Option<i32> {
    match lunch {
        None => Some((clock + travel).max(tw_start)),
        Some(lunch) if clock.max(lunch.earliest) <= lunch.latest => Some(
            (clock + travel + lunch.duration)
                .max(lunch.earliest + lunch.duration)
                .max(tw_start),
        ),
        Some(_) => None,
    }
}

#[inline(always)]
fn lunch_end(clock: i32, lunch: &Lunch) -> Option<i32> {
    let start = clock.max(lunch.earliest);
    (start <= lunch.latest).then_some(start + lunch.duration)
}

/// Timing of one visit: node, window start, end of service and latest feasible begin.
#[derive(Clone, Copy, Default, PartialEq, Debug)]
struct Stop {
    node: u32,
    start: i32,
    finish: i32,
    latest: i32,
}

/// Zones met from the start up to a stop and from the stop to the end, as bit sets.
#[derive(Clone, Copy, Default, PartialEq, Debug)]
struct ZoneMarks {
    behind: u64,
    ahead: u64,
}

/// Route of one vehicle with cached timing for constant-time insertion checks.
#[derive(Clone)]
pub struct Route {
    pub orders: Vec<u32>,
    stops: Vec<Stop>,
    marks: Vec<ZoneMarks>,
    returns: i64,
    load: [i32; MAX_KINDS],
    timed_until: usize,
    lunch_at: usize,
    stamp: u64,
    pub cost: i64,
}

/// Feasible position of an order with the exact change of the route cost.
#[derive(Clone, Copy)]
pub struct Slot {
    pub vehicle: usize,
    pub position: usize,
    pub delta: i64,
    pub meal_first: bool,
}

/// Vehicle data and the order that an insertion scan works with.
struct Probe<'a> {
    problem: &'a Problem,
    data: &'a Vehicle,
    travel: &'a Table<i32, TIME>,
    leg: &'a Table<i64, COST>,
    spot: &'a Spot,
    surcharge: i64,
}

impl<'a> Probe<'a> {
    fn new(problem: &'a Problem, vehicle: usize, order: usize) -> Self {
        let data = &problem.vehicles[vehicle];
        Probe {
            problem,
            data,
            travel: &problem.travel_time[data.transport],
            leg: &problem.leg_cost[data.leg],
            spot: &problem.spots[order],
            surcharge: problem.surcharge(order, vehicle),
        }
    }
}

impl Route {
    fn empty(problem: &Problem, vehicle: usize) -> Self {
        let mut route = Route {
            orders: Vec::new(),
            stops: Vec::new(),
            marks: Vec::new(),
            returns: 0,
            load: [0; MAX_KINDS],
            timed_until: 0,
            lunch_at: best_lunch::<u32>(problem, vehicle, &[])
                .and_then(|(_, position)| position)
                .unwrap_or(NO_LUNCH),
            stamp: 0,
            cost: 0,
        };
        route.stamp = route.fresh_stamp(vehicle);
        route
    }

    fn copy_from(&mut self, source: &Route) {
        self.orders.clone_from(&source.orders);
        self.stops.clone_from(&source.stops);
        self.marks.clone_from(&source.marks);
        self.returns = source.returns;
        self.load = source.load;
        self.timed_until = source.timed_until;
        self.lunch_at = source.lunch_at;
        self.stamp = source.stamp;
        self.cost = source.cost;
    }

    /// Fingerprint of the vehicle, its order sequence and lunch position, equal for equal routes.
    #[inline]
    pub fn stamp(&self) -> u64 {
        self.stamp
    }

    /// How many times the route enters a zone it has already left.
    #[cfg(test)]
    pub fn returns(&self) -> i64 {
        self.returns
    }

    /// Number of visits before lunch, None for a vehicle without a lunch duty.
    pub fn lunch_at(&self) -> Option<usize> {
        (self.lunch_at != NO_LUNCH).then_some(self.lunch_at)
    }

    /// Start minute of the visit at a position.
    pub fn begin_at(&self, problem: &Problem, position: usize) -> i32 {
        self.stops[position].finish - problem.spots[self.orders[position] as usize].service
    }

    fn fresh_stamp(&self, vehicle: usize) -> u64 {
        let seed = mix_stamp(STAMP_MIX, vehicle as u64 + 1);
        let sequence = self
            .orders
            .iter()
            .fold(seed, |stamp, &order| mix_stamp(stamp, u64::from(order) + 1));
        mix_stamp(sequence, self.lunch_at as u64)
    }

    #[inline(always)]
    fn meal<'a>(&self, data: &'a Vehicle, position: usize) -> Option<&'a Lunch> {
        if position == self.lunch_at {
            data.lunch.as_ref()
        } else {
            None
        }
    }

    /// Break taken before the pinned order instead of on this route.
    #[inline(always)]
    fn early(&self, data: &Vehicle) -> Option<Early> {
        data.early.filter(|_| self.lunch_at == NO_LUNCH)
    }

    /// Price a route pays once it gets orders.
    #[inline(always)]
    fn opening(&self, data: &Vehicle) -> i64 {
        data.fixed_cost + self.early(data).map_or(0, |early| early.cost)
    }

    /// Price of the soft end of the route as it stands.
    #[inline(always)]
    fn end_cost(&self, data: &Vehicle) -> i64 {
        self.stops
            .last()
            .map_or(0, |last| data.end_cost(last.finish))
    }

    fn ends_well(&self, data: &Vehicle) -> bool {
        let Some(last) = self.stops.last() else {
            return true;
        };
        let latest = data.shift_end - data.home_time(last.node as usize);
        let lunch_fits = match self.meal(data, self.stops.len()) {
            Some(lunch) => lunch_end(last.finish, lunch).is_some_and(|end| end <= latest),
            None => true,
        };
        last.finish <= latest && lunch_fits
    }

    fn rebuild(&mut self, problem: &Problem, vehicle: usize) -> bool {
        let data = &problem.vehicles[vehicle];
        let travel = &problem.travel_time[data.transport];
        let leg = &problem.leg_cost[data.leg];
        let count = problem.node_count;
        self.stops.clear();
        self.load = [0; MAX_KINDS];
        self.timed_until = 0;
        let (mut clock, mut node) = self.before(data, 0);
        let mut cost = 0;
        for position in 0..self.orders.len() {
            let order = self.orders[position] as usize;
            if !problem.orders[order].allowed[vehicle] {
                return false;
            }
            let demand = &problem.orders[order].demand;
            for (kind, load) in self.load.iter_mut().enumerate() {
                *load += demand[kind];
                if *load > data.capacity[kind] {
                    return false;
                }
            }
            let spot = &problem.spots[order];
            let cell = node * count + spot.node;
            let meal = self.meal(data, position);
            let Some(begin) = reach(clock, travel[cell], spot.tw_start, meal) else {
                return false;
            };
            let finish = begin + spot.service;
            if begin > spot.tw_end || finish > data.shift_end {
                return false;
            }
            cost += leg[cell] + spot.late_cost(begin) + problem.surcharge(order, vehicle);
            if spot.late_weight > 0 || data.soft_end.is_some() {
                self.timed_until = position + 1;
            }
            self.stops.push(Stop {
                node: spot.node as u32,
                start: spot.tw_start,
                finish,
                latest: 0,
            });
            clock = finish;
            node = spot.node;
        }
        if !self.ends_well(data) {
            return false;
        }
        self.mark_zones(problem, vehicle);
        self.cost = if self.orders.is_empty() {
            0
        } else {
            cost + self.opening(data)
                + problem.zone_return * self.returns
                + data.home_cost(node)
                + data.end_cost(clock)
        };
        self.stamp = self.fresh_stamp(vehicle);
        self.settle_latest(problem, vehicle, self.orders.len(), true);
        true
    }

    fn mark_zones(&mut self, problem: &Problem, vehicle: usize) {
        if problem.zone_return == 0 {
            return;
        }
        let data = &problem.vehicles[vehicle];
        let home = problem.zone_bit[data.start_node];
        let trail = data.came_from.map_or(home, |node| problem.zone_bit[node]);
        self.marks.clear();
        let mut behind = home | trail;
        let mut last = home;
        let mut runs = 1 + i64::from(trail != home);
        for stop in &self.stops {
            let zone = problem.zone_bit[stop.node as usize];
            runs += i64::from(zone != last);
            last = zone;
            behind |= zone;
            self.marks.push(ZoneMarks { behind, ahead: 0 });
        }
        let mut ahead = 0;
        for (stop, marks) in self.stops.iter().zip(self.marks.iter_mut()).rev() {
            ahead |= problem.zone_bit[stop.node as usize];
            marks.ahead = ahead;
        }
        self.returns = runs - i64::from(behind.count_ones());
    }

    #[inline(always)]
    fn return_change(&self, probe: &Probe, position: usize) -> i64 {
        let problem = probe.problem;
        if problem.zone_return == 0 {
            return 0;
        }
        let zone = problem.zone_bit[probe.spot.node];
        let (before, behind) = match position.checked_sub(1) {
            Some(previous) => (
                problem.zone_bit[self.stops[previous].node as usize],
                self.marks[previous].behind,
            ),
            None => {
                let home = problem.zone_bit[probe.data.start_node];
                let trail = probe
                    .data
                    .came_from
                    .map_or(0, |node| problem.zone_bit[node]);
                (home, home | trail)
            }
        };
        let (after, ahead) = match self.stops.get(position) {
            Some(next) => (
                problem.zone_bit[next.node as usize],
                self.marks[position].ahead,
            ),
            None => (0, 0),
        };
        let runs = if zone == before || zone == after {
            0
        } else if before == after {
            2
        } else {
            1
        };
        let known = (behind | ahead) & zone != 0;
        problem.zone_return * (runs - i64::from(!known))
    }

    fn arrange(&mut self, problem: &Problem, vehicle: usize) -> bool {
        if problem.vehicles[vehicle].lunch.is_none() {
            return self.rebuild(problem, vehicle);
        }
        match best_lunch(problem, vehicle, &self.orders) {
            Some((_, position)) => {
                self.lunch_at = position.unwrap_or(NO_LUNCH);
                self.rebuild(problem, vehicle)
            }
            None => false,
        }
    }

    fn settle_lunch(&mut self, problem: &Problem, vehicle: usize) {
        if problem.vehicles[vehicle].lunch.is_none() {
            return;
        }
        let (_, settled) = best_lunch(problem, vehicle, &self.orders)
            .expect("a route with a feasible lunch keeps one");
        let position = settled.unwrap_or(NO_LUNCH);
        if position != self.lunch_at {
            self.lunch_at = position;
            let rebuilt = self.rebuild(problem, vehicle);
            assert!(rebuilt, "the settled lunch position is feasible");
        }
    }

    fn settle_latest(&mut self, problem: &Problem, vehicle: usize, from: usize, full: bool) {
        let data = &problem.vehicles[vehicle];
        let travel = &problem.travel_time[data.transport];
        let count = problem.node_count;
        let length = self.orders.len();
        let mut position = (from + 1).min(length);
        while position > 0 {
            position -= 1;
            let spot = &problem.spots[self.orders[position] as usize];
            let meal = self.meal(data, position + 1);
            let bound = match (self.stops.get(position + 1), meal) {
                (Some(next), None) => next.latest - travel[spot.node * count + next.node as usize],
                (Some(next), Some(lunch)) => {
                    let leg = travel[spot.node * count + next.node as usize];
                    (next.latest - leg - lunch.duration).min(lunch.latest)
                }
                (None, None) => data.shift_end - data.home_time(spot.node),
                (None, Some(lunch)) => {
                    let end = data.shift_end - data.home_time(spot.node);
                    lunch.latest.min(end - lunch.duration)
                }
            };
            let latest = spot.tw_end.min(bound - spot.service);
            if !full && position < from && self.stops[position].latest == latest {
                return;
            }
            self.stops[position].latest = latest;
        }
    }

    fn insert_at(
        &mut self,
        problem: &Problem,
        vehicle: usize,
        order: usize,
        slot: Slot,
    ) -> Option<i64> {
        let probe = Probe::new(problem, vehicle, order);
        let count = problem.node_count;
        let spot = probe.spot;
        let position = slot.position;
        let here = position == self.lunch_at;
        let ending = self.end_cost(probe.data);
        let (clock, node) = self.before(probe.data, position);
        let cell = node * count + spot.node;
        let meal = probe
            .data
            .lunch
            .as_ref()
            .filter(|_| here && slot.meal_first);
        let begin = reach(clock, probe.travel[cell], spot.tw_start, meal);
        let mut feasible =
            begin.is_some_and(|begin| begin <= spot.tw_end) && self.admits(problem, vehicle, order);
        let begin = begin.unwrap_or(clock);
        let mut change = probe.leg[cell]
            + spot.late_cost(begin)
            + probe.surcharge
            + self.return_change(&probe, position);
        if self.orders.is_empty() {
            change += self.opening(probe.data);
        }
        if let Some(next) = self.stops.get(position) {
            let next_node = next.node as usize;
            change +=
                probe.leg[spot.node * count + next_node] - probe.leg[node * count + next_node];
        } else {
            change += probe.data.home_cost(spot.node);
            if !self.orders.is_empty() {
                change -= probe.data.home_cost(node);
            }
        }
        if self.lunch_at != NO_LUNCH && (position < self.lunch_at || (here && !slot.meal_first)) {
            self.lunch_at += 1;
        }
        self.orders.insert(position, order as u32);
        self.stops.insert(
            position,
            Stop {
                node: spot.node as u32,
                start: spot.tw_start,
                finish: begin + spot.service,
                latest: 0,
            },
        );
        for (load, demand) in self.load.iter_mut().zip(&problem.orders[order].demand) {
            *load += demand;
        }
        if position < self.timed_until {
            self.timed_until += 1;
        } else if spot.late_weight > 0 || probe.data.soft_end.is_some() {
            self.timed_until = position + 1;
        }
        let (shifted, downstream) = self.push_downstream(&probe, position + 1);
        change += shifted + self.end_cost(probe.data) - ending;
        feasible &= downstream && self.ends_well(probe.data);
        self.mark_zones(problem, vehicle);
        self.cost += change;
        self.stamp = self.fresh_stamp(vehicle);
        self.settle_latest(problem, vehicle, position, false);
        feasible.then_some(change)
    }

    fn push_downstream(&mut self, probe: &Probe, from: usize) -> (i64, bool) {
        let problem = probe.problem;
        let count = problem.node_count;
        let mut change = 0;
        for position in from..self.stops.len() {
            let previous = self.stops[position - 1];
            let spot = &problem.spots[self.orders[position] as usize];
            let leg = probe.travel[previous.node as usize * count + spot.node];
            let meal = self.meal(probe.data, position);
            let Some(begin) = reach(previous.finish, leg, spot.tw_start, meal) else {
                return (change, false);
            };
            let old_begin = self.stops[position].finish - spot.service;
            if begin == old_begin {
                break;
            }
            if begin > spot.tw_end {
                return (change, false);
            }
            change += spot.late_cost(begin) - spot.late_cost(old_begin);
            self.stops[position].finish = begin + spot.service;
        }
        (change, true)
    }

    #[inline(always)]
    fn before(&self, data: &Vehicle, position: usize) -> (i32, usize) {
        match position.checked_sub(1) {
            Some(previous) => {
                let stop = &self.stops[previous];
                (stop.finish, stop.node as usize)
            }
            None => (
                self.early(data)
                    .map_or(data.shift_start, |early| early.clock),
                data.start_node,
            ),
        }
    }

    fn equals_rebuilt(&self, problem: &Problem, vehicle: usize) -> bool {
        let mut rebuilt = self.clone();
        rebuilt.rebuild(problem, vehicle)
            && rebuilt.stops == self.stops
            && rebuilt.marks == self.marks
            && rebuilt.returns == self.returns
            && rebuilt.load == self.load
            && rebuilt.timed_until == self.timed_until
            && rebuilt.stamp == self.stamp
            && rebuilt.cost == self.cost
    }

    /// True when static rules and equipment allow adding the order.
    #[inline]
    pub fn admits(&self, problem: &Problem, vehicle: usize, order: usize) -> bool {
        let row = &problem.orders[order];
        if !row.allowed[vehicle] {
            return false;
        }
        let capacity = &problem.vehicles[vehicle].capacity;
        (0..MAX_KINDS).all(|kind| self.load[kind] + row.demand[kind] <= capacity[kind])
    }

    #[inline(always)]
    fn delta_after(
        &self,
        probe: &Probe,
        (clock, node): (i32, usize),
        position: usize,
        (meal_first, meal_later): (Option<&Lunch>, Option<&Lunch>),
    ) -> Option<i64> {
        let problem = probe.problem;
        let count = problem.node_count;
        let spot = probe.spot;
        let cell = node * count + spot.node;
        let begin = reach(clock, probe.travel[cell], spot.tw_start, meal_first)?;
        if begin > spot.tw_end {
            return None;
        }
        let finish = begin + spot.service;
        let own = probe.leg[cell]
            + spot.late_cost(begin)
            + probe.surcharge
            + self.return_change(probe, position);
        let Some(next) = self.stops.get(position) else {
            let latest = probe.data.shift_end - probe.data.home_time(spot.node);
            if finish > latest {
                return None;
            }
            if let Some(lunch) = meal_later {
                lunch_end(finish, lunch).filter(|&end| end <= latest)?;
            }
            let opening = if self.orders.is_empty() {
                self.opening(probe.data)
            } else {
                -probe.data.home_cost(node)
            };
            let ending = probe.data.end_cost(finish) - self.end_cost(probe.data);
            return Some(own + opening + probe.data.home_cost(spot.node) + ending);
        };
        let next_node = next.node as usize;
        let next_cell = spot.node * count + next_node;
        let next_begin = reach(finish, probe.travel[next_cell], next.start, meal_later)?;
        if next_begin > next.latest {
            return None;
        }
        let detour = probe.leg[next_cell] - probe.leg[node * count + next_node];
        let shifted = if position < self.timed_until {
            self.lateness_change(probe, position, next_begin)
        } else {
            0
        };
        Some(own + detour + shifted)
    }

    #[inline(always)]
    fn options(&self, probe: &Probe, from: (i32, usize), position: usize) -> Option<(i64, bool)> {
        let plain = |meals| self.delta_after(probe, from, position, meals);
        let Some(lunch) = self.meal(probe.data, position) else {
            return plain((None, None)).map(|delta| (delta, false));
        };
        let later = plain((None, Some(lunch))).map(|delta| (delta, false));
        let first = plain((Some(lunch), None)).map(|delta| (delta, true));
        match (later, first) {
            (Some(later), Some(first)) if first.0 < later.0 => Some(first),
            (later, first) => later.or(first),
        }
    }

    #[inline(always)]
    fn scan(
        &self,
        probe: &Probe,
        vehicle: usize,
        (low, high): (usize, usize),
        option: impl Fn((i32, usize), usize) -> Option<(i64, bool)>,
    ) -> Option<Slot> {
        let mut from = self.before(probe.data, low);
        let mut best: Option<Slot> = None;
        for position in low..=high {
            if let Some((delta, meal_first)) = option(from, position) {
                if best.is_none_or(|slot| delta < slot.delta) {
                    best = Some(Slot {
                        vehicle,
                        position,
                        delta,
                        meal_first,
                    });
                }
            }
            if let Some(stop) = self.stops.get(position) {
                from = (stop.finish, stop.node as usize);
            }
        }
        best
    }

    /// Cheapest way to insert an admitted order at a position, None when infeasible.
    pub fn slot_at(
        &self,
        problem: &Problem,
        vehicle: usize,
        order: usize,
        position: usize,
    ) -> Option<Slot> {
        let probe = Probe::new(problem, vehicle, order);
        let from = self.before(probe.data, position);
        self.options(&probe, from, position)
            .map(|(delta, meal_first)| Slot {
                vehicle,
                position,
                delta,
                meal_first,
            })
    }

    fn lateness_change(&self, probe: &Probe, from: usize, new_begin: i32) -> i64 {
        let problem = probe.problem;
        let count = problem.node_count;
        let mut position = from;
        let mut begin = new_begin;
        let mut change = 0;
        loop {
            let spot = &problem.spots[self.orders[position] as usize];
            let old_begin = self.stops[position].finish - spot.service;
            if begin == old_begin {
                return change;
            }
            change += spot.late_cost(begin) - spot.late_cost(old_begin);
            position += 1;
            if position >= self.timed_until {
                if position == self.stops.len() {
                    let data = probe.data;
                    change += data.end_cost(begin + spot.service)
                        - data.end_cost(old_begin + spot.service);
                }
                return change;
            }
            let next = &self.stops[position];
            let leg = probe.travel[spot.node * count + next.node as usize];
            let meal = self.meal(probe.data, position);
            match reach(begin + spot.service, leg, next.start, meal) {
                Some(next_begin) => begin = next_begin,
                None => return change,
            }
        }
    }

    /// Range of positions where the time window of the order can meet the route timing.
    #[inline]
    pub fn window(&self, problem: &Problem, order: usize) -> (usize, usize) {
        let spot = &problem.spots[order];
        let earliest_next = spot.tw_start + spot.service;
        let low = self
            .stops
            .iter()
            .take_while(|stop| stop.latest < earliest_next)
            .count();
        let reach = self.stops[low..]
            .iter()
            .take_while(|stop| stop.finish <= spot.tw_end)
            .count();
        (low, low + reach)
    }

    /// Cheapest feasible position of an order in this route.
    pub fn best_position(&self, problem: &Problem, vehicle: usize, order: usize) -> Option<Slot> {
        if !self.admits(problem, vehicle, order) {
            return None;
        }
        let probe = Probe::new(problem, vehicle, order);
        let range = self.window(problem, order);
        if self.lunch_at == NO_LUNCH {
            return self.scan(&probe, vehicle, range, |from, position| {
                self.delta_after(&probe, from, position, (None, None))
                    .map(|delta| (delta, false))
            });
        }
        self.scan(&probe, vehicle, range, |from, position| {
            self.options(&probe, from, position)
        })
    }

    /// Cheapest feasible position of an order among those the predicate does not skip.
    pub fn best_position_except(
        &self,
        problem: &Problem,
        vehicle: usize,
        order: usize,
        skipped: impl Fn(usize) -> bool,
    ) -> Option<Slot> {
        if !self.admits(problem, vehicle, order) {
            return None;
        }
        let probe = Probe::new(problem, vehicle, order);
        let range = self.window(problem, order);
        self.scan(&probe, vehicle, range, |from, position| {
            if skipped(position) {
                None
            } else {
                self.options(&probe, from, position)
            }
        })
    }
}

/// Assignment of orders to routes with incremental totals and a log of touched routes.
#[derive(Clone)]
pub struct Plan {
    pub routes: Vec<Route>,
    pub vehicle_of: Vec<u16>,
    route_sum: i64,
    drop_sum: i64,
    span_cost: i64,
    span_weight: i64,
    pinned: i64,
    assigned: usize,
    touched: Vec<bool>,
    touched_list: Vec<u16>,
}

impl Plan {
    /// Plan with every order unassigned.
    pub fn empty(problem: &Problem) -> Self {
        let mut plan = Plan {
            routes: (0..problem.vehicles.len())
                .map(|vehicle| Route::empty(problem, vehicle))
                .collect(),
            vehicle_of: vec![NO_VEHICLE; problem.orders.len()],
            route_sum: 0,
            drop_sum: problem.spots.iter().map(|spot| spot.penalty).sum(),
            span_cost: 0,
            span_weight: problem.span_weight,
            pinned: problem.pinned_cost,
            assigned: 0,
            touched: vec![false; problem.vehicles.len()],
            touched_list: Vec::new(),
        };
        plan.refresh_span(problem);
        plan
    }

    fn refresh_span(&mut self, problem: &Problem) {
        if self.span_weight == 0 {
            return;
        }
        let busy = self.routes.iter().enumerate();
        let loads = busy.filter_map(|(vehicle, route)| route_span(problem, vehicle, &route.orders));
        self.span_cost = self.span_weight * load_span(loads);
    }

    /// Lunch position of every route.
    pub fn lunches(&self) -> Vec<Option<usize>> {
        self.routes
            .iter()
            .map(|route| route.lunch_at().filter(|_| !route.orders.is_empty()))
            .collect()
    }

    /// Builds a plan from routes, keeping only orders that stay feasible in sequence.
    pub fn from_routes(problem: &Problem, routes: &[Vec<usize>]) -> Self {
        let mut plan = Plan::empty(problem);
        for (vehicle, orders) in routes.iter().enumerate() {
            for &order in orders {
                if order >= problem.orders.len() || plan.vehicle_of[order] != NO_VEHICLE {
                    continue;
                }
                let route = &plan.routes[vehicle];
                let position = route.orders.len();
                if !route.admits(problem, vehicle, order) {
                    continue;
                }
                if let Some(slot) = route.slot_at(problem, vehicle, order, position) {
                    plan.insert(problem, order, slot);
                }
            }
        }
        plan.forget_touched();
        plan
    }

    /// Routes as plain order index lists.
    pub fn to_routes(&self) -> Vec<Vec<usize>> {
        self.routes
            .iter()
            .map(|route| route.orders.iter().map(|&order| order as usize).collect())
            .collect()
    }

    /// Total cost: routes, penalties of unassigned orders, load span and pinned first visits.
    #[inline]
    pub fn total(&self) -> i64 {
        self.route_sum + self.drop_sum + self.span_cost + self.pinned
    }

    /// Sum of penalties of the orders left unassigned.
    pub fn drop_cost(&self) -> i64 {
        self.drop_sum
    }

    /// Number of assigned orders.
    pub fn assigned(&self) -> usize {
        self.assigned
    }

    /// Number of non-empty routes.
    pub fn used_routes(&self) -> usize {
        self.routes
            .iter()
            .filter(|route| !route.orders.is_empty())
            .count()
    }

    /// True when the order is on some route.
    #[inline]
    pub fn is_assigned(&self, order: usize) -> bool {
        self.vehicle_of[order] != NO_VEHICLE
    }

    fn touch(&mut self, vehicle: usize) {
        if !self.touched[vehicle] {
            self.touched[vehicle] = true;
            self.touched_list.push(vehicle as u16);
        }
    }

    /// True when the route changed since the log was last cleared.
    #[inline]
    pub fn is_touched(&self, vehicle: usize) -> bool {
        self.touched[vehicle]
    }

    /// Vehicles whose routes changed since the log was last cleared.
    pub fn touched(&self) -> &[u16] {
        &self.touched_list
    }

    /// Clears the log of touched routes.
    pub fn forget_touched(&mut self) {
        for &vehicle in &self.touched_list {
            self.touched[vehicle as usize] = false;
        }
        self.touched_list.clear();
    }

    /// Inserts an order into a slot found on the current state of the route.
    pub fn insert(&mut self, problem: &Problem, order: usize, slot: Slot) {
        let route = &mut self.routes[slot.vehicle];
        let change = route.insert_at(problem, slot.vehicle, order, slot);
        assert!(
            change == Some(slot.delta),
            "insertion slot does not match the route"
        );
        debug_assert!(route.equals_rebuilt(problem, slot.vehicle));
        let inserted = route.cost;
        route.settle_lunch(problem, slot.vehicle);
        self.route_sum += slot.delta + route.cost - inserted;
        self.drop_sum -= problem.spots[order].penalty;
        self.vehicle_of[order] = slot.vehicle as u16;
        self.assigned += 1;
        self.refresh_span(problem);
        self.touch(slot.vehicle);
    }

    /// Replaces a route, dropping tail orders until the sequence is feasible.
    pub fn set_route(&mut self, problem: &Problem, vehicle: usize, orders: &[u32]) {
        let old_cost = self.routes[vehicle].cost;
        for index in 0..self.routes[vehicle].orders.len() {
            let order = self.routes[vehicle].orders[index] as usize;
            self.vehicle_of[order] = NO_VEHICLE;
            self.drop_sum += problem.spots[order].penalty;
            self.assigned -= 1;
        }
        let route = &mut self.routes[vehicle];
        route.orders.clear();
        route.orders.extend_from_slice(orders);
        while !route.arrange(problem, vehicle) {
            route.orders.pop();
        }
        self.route_sum += route.cost - old_cost;
        for index in 0..self.routes[vehicle].orders.len() {
            let order = self.routes[vehicle].orders[index] as usize;
            self.vehicle_of[order] = vehicle as u16;
            self.drop_sum -= problem.spots[order].penalty;
            self.assigned += 1;
        }
        self.refresh_span(problem);
        self.touch(vehicle);
    }

    /// Removes the orders of one route selected by a predicate on route positions.
    pub fn remove_where(
        &mut self,
        problem: &Problem,
        vehicle: usize,
        scratch: &mut Vec<u32>,
        doomed: impl Fn(usize, u32) -> bool,
    ) {
        scratch.clear();
        for (position, &order) in self.routes[vehicle].orders.iter().enumerate() {
            if !doomed(position, order) {
                scratch.push(order);
            }
        }
        self.set_route(problem, vehicle, scratch);
    }

    /// Makes the touched routes of both plans equal to the routes of the source.
    pub fn sync_from(&mut self, source: &Plan, vehicles: &[u16]) {
        for &vehicle in vehicles {
            for &order in &self.routes[vehicle as usize].orders {
                self.vehicle_of[order as usize] = NO_VEHICLE;
            }
        }
        for &vehicle in vehicles {
            let route = &source.routes[vehicle as usize];
            self.routes[vehicle as usize].copy_from(route);
            for &order in &route.orders {
                self.vehicle_of[order as usize] = vehicle;
            }
        }
        self.route_sum = source.route_sum;
        self.drop_sum = source.drop_sum;
        self.span_cost = source.span_cost;
        self.assigned = source.assigned;
    }

    /// Copies the whole plan without reallocating.
    pub fn copy_from(&mut self, source: &Plan) {
        for (target, route) in self.routes.iter_mut().zip(&source.routes) {
            target.copy_from(route);
        }
        self.vehicle_of.clone_from(&source.vehicle_of);
        self.route_sum = source.route_sum;
        self.drop_sum = source.drop_sum;
        self.span_cost = source.span_cost;
        self.assigned = source.assigned;
        self.forget_touched();
    }

    /// Cheapest feasible slot of an order over the given vehicles.
    pub fn best_slot(
        &self,
        problem: &Problem,
        order: usize,
        vehicles: impl Iterator<Item = usize>,
    ) -> Option<Slot> {
        let mut best: Option<Slot> = None;
        for vehicle in vehicles {
            let Some(slot) = self.routes[vehicle].best_position(problem, vehicle, order) else {
                continue;
            };
            if best.is_none_or(|current| slot.delta < current.delta) {
                best = Some(slot);
            }
        }
        best
    }
}

#[cfg(test)]
pub mod tests {
    use super::*;
    use crate::instance::Lunch;
    use crate::instance::{Instance, Objective, SoftEnd};
    use crate::rng::Rng;
    use crate::route::{route_cost_at, OrderIndex};

    pub fn load(name: &str, objective: Objective) -> Problem {
        let path = format!("{}/instances/{name}.json", env!("CARGO_MANIFEST_DIR"));
        let instance: Instance =
            serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap();
        Problem::new(instance, objective).unwrap()
    }

    pub fn scrambled(name: &str, objective: Objective, seed: u64) -> Problem {
        let path = format!("{}/instances/{name}.json", env!("CARGO_MANIFEST_DIR"));
        let mut instance: Instance =
            serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap();
        let mut rng = Rng::new(seed, 77);
        for matrix in instance.time_min.values_mut() {
            for row in matrix.iter_mut() {
                for cell in row.iter_mut() {
                    *cell = (*cell * (50 + rng.below(120) as i32)) / 100;
                }
            }
        }
        let fleet = instance.vehicles.len();
        for order in instance.orders.iter_mut() {
            if rng.chance(0.3) {
                order.urgent = true;
                order.urgent_bound = Some(order.tw_start);
            }
            if seed % 2 == 1 && rng.chance(0.6) {
                order.home = Some(rng.below(fleet + 1) as i64 - 1);
            }
            if seed.is_multiple_of(3) && rng.chance(0.3) {
                order.late_bound = Some(order.tw_end);
                order.late_weight = Some(5000);
                order.tw_end += 120;
            }
        }
        if seed % 2 == 1 {
            instance.weights.stability = 3000;
            instance.weights.span_per_min = 10;
            for vehicle in instance.vehicles.iter_mut() {
                vehicle.load_done = rng.below(200) as i32;
                if rng.chance(0.3) {
                    vehicle.fixed_cost = Some(0);
                }
            }
        }
        if seed % 5 >= 2 {
            instance.weights.zone_return = 40_000;
            for zone in instance.zone.iter_mut() {
                *zone = rng.below(3) as i64;
            }
        }
        if seed % 4 >= 2 {
            instance.lunch = Some(Lunch {
                earliest: 780,
                latest: 855,
                duration: 45,
            });
            for vehicle in instance.vehicles.iter_mut() {
                vehicle.lunch = rng.chance(0.7);
            }
        }
        if seed % 7 >= 5 {
            let nodes = instance.zone.len();
            for vehicle in instance.vehicles.iter_mut() {
                if rng.chance(0.7) {
                    vehicle.end_node = Some(rng.below(nodes));
                }
            }
        }
        if seed % 3 == 2 {
            for vehicle in instance.vehicles.iter_mut() {
                if rng.chance(0.6) {
                    vehicle.soft_end = Some(SoftEnd {
                        at: vehicle.shift_start + rng.below(400) as i32,
                        weight: 1 + rng.below(300) as i64,
                    });
                }
            }
        }
        if seed % 4 == 3 {
            for vehicle in (0..instance.vehicles.len()).filter(|_| rng.chance(0.4)) {
                let open = instance.vehicles[vehicle].end_node.is_none();
                let taken: Vec<usize> = instance
                    .vehicles
                    .iter()
                    .filter_map(|row| row.first_visit)
                    .collect();
                let free = (0..instance.orders.len()).find(|order| {
                    instance.orders[*order].allowed.contains(&vehicle) && !taken.contains(order)
                });
                let Some(order) = free.filter(|_| open) else {
                    continue;
                };
                let row = &mut instance.orders[order];
                (row.tw_start, row.tw_end) = (800 * (vehicle % 2) as i32, 1440);
                row.demand.fill(0);
                instance.vehicles[vehicle].first_visit = Some(order);
            }
        }
        Problem::new(instance, objective).unwrap()
    }

    fn sequence(route: &Route) -> Vec<usize> {
        route.orders.iter().map(|&order| order.index()).collect()
    }

    pub fn assert_consistent(problem: &Problem, plan: &Plan) {
        let mut seen = vec![false; problem.orders.len()];
        let mut route_sum = 0;
        for (vehicle, route) in plan.routes.iter().enumerate() {
            let lunch_at = route.lunch_at().filter(|_| !route.orders.is_empty());
            assert_eq!(
                route_cost_at(problem, vehicle, &route.orders, lunch_at),
                Some(route.cost)
            );
            assert!(route.equals_rebuilt(problem, vehicle));
            if problem.vehicles[vehicle].lunch.is_some() && !route.orders.is_empty() {
                let settled = best_lunch(problem, vehicle, &route.orders);
                assert_eq!(settled, Some((route.cost, lunch_at)));
            }
            for &order in &route.orders {
                assert!(!seen[order as usize]);
                seen[order as usize] = true;
                assert_eq!(plan.vehicle_of[order as usize], vehicle as u16);
            }
            route_sum += route.cost;
        }
        let dropped: i64 = (0..seen.len())
            .filter(|&order| !seen[order])
            .map(|order| problem.spots[order].penalty)
            .sum();
        for (order, &flag) in seen.iter().enumerate() {
            assert_eq!(plan.is_assigned(order), flag);
        }
        assert_eq!(plan.assigned(), seen.iter().filter(|&&flag| flag).count());
        let routes = plan.to_routes();
        let report = crate::report::evaluate_routes(problem, &routes, &plan.lunches(), Vec::new());
        assert!(report.feasible, "{:?}", report.violations);
        assert_eq!(plan.total(), report.cost.total);
        let constant = report.cost.span + problem.pinned_cost;
        assert_eq!(plan.total() - constant, route_sum + dropped);
    }

    fn exact_change(
        problem: &Problem,
        vehicle: usize,
        route: &Route,
        order: usize,
        position: usize,
    ) -> Option<i64> {
        let mut orders = sequence(route);
        orders.insert(position, order);
        let options: Vec<Option<usize>> = match route.lunch_at() {
            None => vec![None],
            Some(lunch_at) if position < lunch_at => vec![Some(lunch_at + 1)],
            Some(lunch_at) if position == lunch_at => vec![Some(lunch_at), Some(lunch_at + 1)],
            Some(lunch_at) => vec![Some(lunch_at)],
        };
        options
            .into_iter()
            .filter_map(|lunch_at| route_cost_at(problem, vehicle, &orders, lunch_at))
            .min()
            .map(|cost| cost - route.cost)
    }

    fn check_all_insertions(problem: &Problem, plan: &Plan) -> usize {
        let mut feasible = 0;
        for order in 0..problem.orders.len() {
            if plan.is_assigned(order) {
                continue;
            }
            for (vehicle, route) in plan.routes.iter().enumerate() {
                for position in 0..=route.orders.len() {
                    let exact = exact_change(problem, vehicle, route, order, position);
                    let fast = if route.admits(problem, vehicle, order) {
                        route.slot_at(problem, vehicle, order, position)
                    } else {
                        None
                    };
                    assert_eq!(
                        fast.map(|slot| slot.delta),
                        exact,
                        "order {order} vehicle {vehicle} at {position}"
                    );
                    let (low, high) = route.window(problem, order);
                    assert!(exact.is_none() || (low..=high).contains(&position));
                    assert!(exact.is_none() || problem.orders[order].reachable.contains(&vehicle));
                    feasible += usize::from(fast.is_some());
                }
                let best = (0..=route.orders.len())
                    .filter_map(|position| exact_change(problem, vehicle, route, order, position))
                    .min();
                let found = route.best_position(problem, vehicle, order);
                assert_eq!(found.map(|slot| slot.delta), best);
            }
        }
        feasible
    }

    fn random_build(problem: &Problem, rng: &mut Rng, share: f64) -> Plan {
        let mut plan = Plan::empty(problem);
        let mut orders: Vec<usize> = (0..problem.orders.len()).collect();
        for index in (1..orders.len()).rev() {
            orders.swap(index, rng.below(index + 1));
        }
        for order in orders {
            if rng.chance(share) {
                continue;
            }
            let vehicles = problem.orders[order].allowed_vehicles.iter().copied();
            if let Some(slot) = plan.best_slot(problem, order, vehicles) {
                plan.insert(problem, order, slot);
            }
        }
        plan
    }

    #[test]
    fn fast_insertion_matches_full_route_evaluation() {
        let mut feasible = 0;
        for name in ["demo", "yugo-vostok", "yugocentr"] {
            for objective in [
                Objective::MinEngineers,
                Objective::MinDistance,
                Objective::Balanced,
            ] {
                for seed in 0..10 {
                    let problem = if seed < 2 {
                        load(name, objective)
                    } else {
                        scrambled(name, objective, seed)
                    };
                    let mut rng = Rng::new(seed, 5);
                    for share in [0.25, 0.6] {
                        let plan = random_build(&problem, &mut rng, share);
                        assert_consistent(&problem, &plan);
                        feasible += check_all_insertions(&problem, &plan);
                    }
                }
            }
        }
        assert!(
            feasible > 1000,
            "only {feasible} feasible insertions checked"
        );
    }

    #[test]
    fn removal_and_sync_keep_plans_consistent() {
        let problem = scrambled("vostok", Objective::MinEngineers, 9);
        let mut rng = Rng::new(3, 5);
        let current = random_build(&problem, &mut rng, 0.1);
        let mut work = current.clone();
        let mut scratch = Vec::new();
        for _ in 0..200 {
            work.forget_touched();
            for _ in 0..6 {
                let order = rng.below(problem.orders.len());
                let vehicle = work.vehicle_of[order];
                if vehicle != NO_VEHICLE {
                    work.remove_where(&problem, vehicle as usize, &mut scratch, |_, other| {
                        other as usize == order
                    });
                }
            }
            assert_consistent(&problem, &work);
            let touched = work.touched().to_vec();
            work.sync_from(&current, &touched);
            assert_consistent(&problem, &work);
            assert_eq!(work.total(), current.total());
            assert_eq!(work.to_routes(), current.to_routes());
        }
    }
}

# solver.py
# Versión final con restricción de capacidad estricta y evaluación de costos/tiempos.

import numpy as np
import random
import math

class ACO_CVRP_Solver:
    def __init__(self, depot_coord, customer_coords, customer_demands, n_vehicles, vehicle_capacity, params, use_2_opt=True, elitism_weight=1.0, random_seed=None):
        self.depot_coord = depot_coord
        self.customer_coords = customer_coords
        self.customer_demands = [float(d) for d in customer_demands]

        self.cities_coords = [self.depot_coord] + self.customer_coords
        self.demands = [0.0] + self.customer_demands

        self.n_cities = len(self.cities_coords)
        self.n_customers = len(self.customer_coords)
        self.n_vehicles = n_vehicles
        self.vehicle_capacity = float(vehicle_capacity)
        # CORREGIDO: Se elimina la tolerancia para evitar sobrecupo. La capacidad efectiva es la nominal.
        self.effective_vehicle_capacity = self.vehicle_capacity

        self.depot_index = 0
        self.distances = self._calculate_distance_matrix_haversine()

        self.alpha = float(params.get('alpha', 1.0))
        self.beta = float(params.get('beta', 2.0))
        self.rho = float(params.get('rho', 0.1))
        self.Q = float(params.get('Q', 100))

        self.use_2_opt = use_2_opt
        self.elitism_weight = float(elitism_weight)

        self.pheromones = np.ones((self.n_cities, self.n_cities))

        # Lista de candidatos (k-vecinos más cercanos) para acotar la búsqueda en
        # la construcción y el 2-opt a lo relevante, en vez de evaluar todas las ciudades.
        self.k_candidates = max(1, min(15, self.n_cities - 1))
        self.candidate_list = self._build_candidate_lists(self.k_candidates)

        self.random_seed = random_seed
        if random_seed is not None:
            random.seed(random_seed)
            np.random.seed(random_seed)

    def check_fleet_capacity(self):
        """Devuelve (es_factible, demanda_total, capacidad_flota, vehiculos_minimos_requeridos)."""
        total_demand = sum(self.customer_demands)
        fleet_capacity = self.n_vehicles * self.vehicle_capacity
        min_vehicles_needed = math.ceil(total_demand / self.vehicle_capacity) if self.vehicle_capacity > 0 else float('inf')
        return total_demand <= fleet_capacity, total_demand, fleet_capacity, min_vehicles_needed

    def _calculate_distance_matrix_haversine(self):
        R = 6371
        coords = np.array(self.cities_coords, dtype=float)
        lon_rad, lat_rad = np.radians(coords[:, 0]), np.radians(coords[:, 1])
        dlat = lat_rad[:, None] - lat_rad[None, :]
        dlon = lon_rad[:, None] - lon_rad[None, :]
        a = np.sin(dlat / 2)**2 + np.cos(lat_rad[:, None]) * np.cos(lat_rad[None, :]) * np.sin(dlon / 2)**2
        return R * 2 * np.arcsin(np.sqrt(a))

    def _build_candidate_lists(self, k):
        # Para cada ciudad, las k ciudades más cercanas (excluyéndose a sí misma), ordenadas por distancia.
        order = np.argsort(self.distances, axis=1)
        return order[:, 1:k + 1]

    def _select_next_city(self, current_city_idx, unvisited_customers, current_vehicle_load):
        def is_feasible(cust_idx):
            return current_vehicle_load + self.demands[cust_idx] <= self.effective_vehicle_capacity

        candidate_customers = [
            c for c in self.candidate_list[current_city_idx]
            if c in unvisited_customers and is_feasible(c)
        ]
        feasible_customers = candidate_customers if candidate_customers else [
            cust_idx for cust_idx in unvisited_customers if is_feasible(cust_idx)
        ]
        if not feasible_customers:
            return None

        distances = self.distances[current_city_idx, feasible_customers]
        visibility = np.where(distances > 0, 1.0 / distances, 1e9)
        pheromone = self.pheromones[current_city_idx, feasible_customers]
        weights = (pheromone ** self.alpha) * (visibility ** self.beta)

        total_weight = weights.sum()
        if total_weight == 0:
            return random.choice(feasible_customers)

        probabilities = (weights / total_weight).tolist()
        return random.choices(feasible_customers, weights=probabilities, k=1)[0]

    def _two_opt(self, route):
        """2-opt restringido a la lista de candidatos: para cada arista candidata a romper,
        solo evalúa reconexiones con vecinos cercanos (en vez de con todos los nodos de la ruta),
        acotando el costo por pasada a O(n * k) en vez de O(n^2)."""
        n = len(route)
        if n <= 4:
            return route

        position = {city: idx for idx, city in enumerate(route)}
        improved = True
        while improved:
            improved = False
            for i in range(1, n - 1):
                a, b = route[i - 1], route[i]
                dist_ab = self.distances[a, b]

                for c in self.candidate_list[a]:
                    dist_ac = self.distances[a, c]
                    if dist_ac >= dist_ab:
                        break  # candidatos ordenados por distancia: ninguno más lejano puede mejorar desde este lado
                    j = position.get(c, -1) + 1
                    if j <= i or j >= n:
                        continue
                    d = route[j]
                    if dist_ac + self.distances[b, d] < dist_ab + self.distances[c, d]:
                        route[i:j] = route[j - 1:i - 1:-1]
                        for idx in range(i, j):
                            position[route[idx]] = idx
                        improved = True
                        b = route[i]
                        dist_ab = self.distances[a, b]

                for d in self.candidate_list[b]:
                    dist_bd = self.distances[b, d]
                    if dist_bd >= dist_ab:
                        break
                    j = position.get(d, -1)
                    if j <= i or j >= n:
                        continue
                    c = route[j - 1]
                    if self.distances[a, c] + dist_bd < dist_ab + self.distances[c, d]:
                        route[i:j] = route[j - 1:i - 1:-1]
                        for idx in range(i, j):
                            position[route[idx]] = idx
                        improved = True
                        b = route[i]
                        dist_ab = self.distances[a, b]
        return route

    def _construct_solution_for_ant(self):
        solution_routes, unvisited = [], set(range(1, self.n_cities))
        for _ in range(self.n_vehicles):
            if not unvisited: break
            current_route, current_city, current_load = [self.depot_index], self.depot_index, 0.0
            while unvisited:
                next_city = self._select_next_city(current_city, unvisited, current_load)
                if next_city is None: break
                current_load += self.demands[next_city]
                current_route.append(next_city)
                unvisited.discard(next_city)
                current_city = next_city
            current_route.append(self.depot_index)
            if self.use_2_opt: current_route = self._two_opt(current_route)
            if len(current_route) > 2: solution_routes.append(current_route)
        cost = sum(self.distances[route[i], route[i+1]] for route in solution_routes for i in range(len(route)-1))
        return solution_routes, cost, unvisited

    def nearest_neighbor_baseline(self):
        """Heurística simple de vecino más cercano (sin ACO), usada como referencia
        para cuantificar cuánto mejora la colonia de hormigas frente a un método ingenuo."""
        unvisited = set(range(1, self.n_cities))
        solution_routes = []
        for _ in range(self.n_vehicles):
            if not unvisited: break
            current_route, current_city, current_load = [self.depot_index], self.depot_index, 0.0
            while True:
                feasible = [c for c in unvisited if current_load + self.demands[c] <= self.effective_vehicle_capacity]
                if not feasible: break
                next_city = min(feasible, key=lambda c: self.distances[current_city, c])
                current_load += self.demands[next_city]
                current_route.append(next_city)
                unvisited.discard(next_city)
                current_city = next_city
            current_route.append(self.depot_index)
            if len(current_route) > 2: solution_routes.append(current_route)
        cost = sum(self.distances[route[i], route[i+1]] for route in solution_routes for i in range(len(route)-1))
        if unvisited:
            return None, float('inf')
        return solution_routes, cost

    def solve(self, n_ants, n_iterations, progress_callback=None, early_stopping_patience=None):
        best_overall_routes, best_overall_cost = None, float('inf')
        cost_history = []
        iterations_without_improvement = 0
        stopped_early_at = None
        last_iteration_stats = {'feasible_ants': 0, 'avg_unassigned': 0.0}

        for iteration in range(n_iterations):
            iteration_solutions = []
            failed_unassigned_counts = []
            improved_this_iteration = False
            for _ in range(n_ants):
                routes, cost, unvisited = self._construct_solution_for_ant()
                if not unvisited:
                    iteration_solutions.append({'routes': routes, 'cost': cost})
                    if cost < best_overall_cost:
                        best_overall_cost, best_overall_routes = cost, routes
                        improved_this_iteration = True
                else:
                    failed_unassigned_counts.append(len(unvisited))
            iterations_without_improvement = 0 if improved_this_iteration else iterations_without_improvement + 1

            last_iteration_stats = {
                'feasible_ants': len(iteration_solutions),
                'avg_unassigned': (sum(failed_unassigned_counts) / len(failed_unassigned_counts)) if failed_unassigned_counts else 0.0
            }

            self.pheromones *= (1.0 - self.rho)
            for sol in iteration_solutions:
                if sol['cost'] > 0:
                    deposit_value = self.Q / sol['cost']
                    for route in sol['routes']:
                        for i in range(len(route) - 1):
                            u, v = route[i], route[i+1]
                            self.pheromones[u, v] += deposit_value
                            self.pheromones[v, u] += deposit_value
            if best_overall_routes:
                elitist_deposit = self.elitism_weight * (self.Q / best_overall_cost)
                for route in best_overall_routes:
                    for i in range(len(route) - 1):
                        u, v = route[i], route[i+1]
                        self.pheromones[u, v] += elitist_deposit
                        self.pheromones[v, u] += elitist_deposit

            # Límites Max-Min (MMAS) para evitar estancamiento prematuro y desbordes numéricos.
            if best_overall_routes and self.rho > 0:
                tau_max = self.Q / (self.rho * best_overall_cost)
                tau_min = tau_max / (2 * self.n_cities)
                np.clip(self.pheromones, tau_min, tau_max, out=self.pheromones)

            cost_history.append(best_overall_cost if best_overall_cost != float('inf') else None)

            if progress_callback: progress_callback(iteration + 1, n_iterations, best_overall_cost)

            if early_stopping_patience and iterations_without_improvement >= early_stopping_patience:
                stopped_early_at = iteration + 1
                break

        diagnostics = {
            'cost_history': cost_history,
            'stopped_early_at': stopped_early_at,
            'last_iteration_stats': last_iteration_stats,
        }
        return best_overall_routes, best_overall_cost, diagnostics

    # MODIFICADO: Ahora acepta parámetros de simulación para calcular costo y duración.
    def evaluate_solution(self, solution, cost_per_km, speed_kmh, service_time_min):
        solution_routes = solution.get('routes', [])
        if not solution_routes:
            return {
                'total_distance_km': 0, 'num_vehicles_used': 0, 'route_details': [],
                'customers_visited_count': 0, 'avg_vehicle_utilization_percent': 0,
                'total_cost': 0, 'total_duration_hours': 0
            }

        metrics = {'route_details': []}
        all_visited_customers, total_demand_serviced = set(), 0

        for route in solution_routes:
            dist = sum(self.distances[route[i], route[i+1]] for i in range(len(route)-1))
            route_customers = route[1:-1]
            load = sum(self.demands[city_idx] for city_idx in route_customers)
            stops = len(route_customers)

            # NUEVOS CÁLCULOS
            cost = dist * cost_per_km
            travel_time_h = dist / speed_kmh if speed_kmh > 0 else 0
            service_time_h = stops * (service_time_min / 60.0)
            duration_h = travel_time_h + service_time_h

            metrics['route_details'].append({
                'sequence': route_customers, 'distance': dist, 'load': load,
                'stops': stops, 'utilization': (load / self.vehicle_capacity) * 100 if self.vehicle_capacity > 0 else 0,
                'cost': cost, 'duration_hours': duration_h # NUEVO
            })
            for c in route_customers: all_visited_customers.add(c)
            total_demand_serviced += load

        metrics['total_distance_km'] = sum(r['distance'] for r in metrics['route_details'])
        metrics['total_cost'] = sum(r['cost'] for r in metrics['route_details']) # NUEVO
        metrics['total_duration_hours'] = sum(r['duration_hours'] for r in metrics['route_details']) # NUEVO

        metrics['num_vehicles_used'] = len(solution_routes)
        metrics['customers_visited_count'] = len(all_visited_customers)
        num_used = metrics['num_vehicles_used']
        metrics['avg_vehicle_utilization_percent'] = (total_demand_serviced / (num_used * self.vehicle_capacity)) * 100 if num_used > 0 and self.vehicle_capacity > 0 else 0
        return metrics

import numpy as np


def calculate_pen_up_distance(paths, start_pos=(0.0, 0.0)):
    """
    Computes total non-productive 'pen-up' (G0) Euclidean travel distance
    from `start_pos` through all polylines in `paths`.
    """
    if not paths:
        return 0.0

    total_idle = 0.0
    current_pos = np.asarray(start_pos, dtype=np.float64)

    for path in paths:
        entry_point = path[0]
        exit_point = path[-1]
        total_idle += float(np.linalg.norm(entry_point - current_pos))
        current_pos = exit_point

    return total_idle


def knn(paths, start_pos=(0.0, 0.0)):
    """
    Orders polylines using a greedy Nearest Neighbor
    heuristic with bidirectional endpoint reversal (S_i <-> E_i).

    Args:
        paths: List of 2D NumPy arrays of shape (K, 2).
        start_pos: Tuple (x, y) representing the plotter's initial pen position.

    Returns:
        List of oriented 2D NumPy arrays ordered for minimal pen-up travel.
    """
    n = len(paths)

    if n == 0:
        return []
    # Pre-extract entry (start) and exit (end) coordinates into (n, 2) matrices

    starts = np.array([p[0] for p in paths], dtype=np.float64)
    ends = np.array([p[-1] for p in paths], dtype=np.float64)

    visited = np.zeros(n, dtype=bool)
    ordered_paths = []
    current_pos = np.asarray(start_pos, dtype=np.float64)

    for _ in range(n):
        # Compute Euclidean distance from current pen position to all starts and ends
        dist_fwd = np.linalg.norm(starts - current_pos, axis=1)
        dist_rev = np.linalg.norm(ends - current_pos, axis=1)

        # Mask already visited paths so they cannot be selected again
        dist_fwd[visited] = np.inf
        dist_rev[visited] = np.inf

        best_fwd_idx = int(np.argmin(dist_fwd))
        best_rev_idx = int(np.argmin(dist_rev))

        if dist_rev[best_rev_idx] < dist_fwd[best_fwd_idx]:
            chosen_idx = best_rev_idx
            # Reverse vertex order so old exit becomes new entry
            chosen_path = paths[chosen_idx][::-1].copy()
        else:
            chosen_idx = best_fwd_idx
            chosen_path = paths[chosen_idx].copy()

        visited[chosen_idx] = True
        ordered_paths.append(chosen_path)

        # Advance pen position to the exit vertex of the chosen polyline
        current_pos = chosen_path[-1]

    return ordered_paths


def two_opt_refine(paths, start_pos=(0.0, 0.0), return_to_origin=False, max_passes=15):
    """
    Vectorized Phase 2 TSP Refinement: Evaluates all candidate 2-Opt swaps for each
    anchor `i` simultaneously in NumPy, reducing runtime from minutes to milliseconds.
    """
    n = len(paths)
    if n < 2:
        return [p.copy() for p in paths]

    refined_paths = [p.copy() for p in paths]
    origin = np.asarray(start_pos, dtype=np.float64)

    starts = np.array([p[0] for p in refined_paths], dtype=np.float64)
    ends = np.array([p[-1] for p in refined_paths], dtype=np.float64)

    for _ in range(max_passes):
        improved = False

        for i in range(-1, n - 1):
            prev_exit = origin if i == -1 else ends[i]
            first_start = starts[i + 1]

            # Distance from prev_exit to current block start (scalar)
            d_prev_first = np.hypot(prev_exit[0] - first_start[0], prev_exit[1] - first_start[1])

            # Vectorized distances from prev_exit to all candidate block ends (j = i+1 ... n-1)
            last_ends = ends[i + 1 : n]
            d_prev_last = np.hypot(prev_exit[0] - last_ends[:, 0], prev_exit[1] - last_ends[:, 1])

            # Vectorized distances for the second broken edge (j -> j+1)
            if i + 2 < n:
                next_entries = starts[i + 2 : n]
                d_last_next = np.hypot(
                    last_ends[:-1, 0] - next_entries[:, 0],
                    last_ends[:-1, 1] - next_entries[:, 1]
                )
                d_first_next = np.hypot(
                    first_start[0] - next_entries[:, 0],
                    first_start[1] - next_entries[:, 1]
                )
            else:
                d_last_next = np.empty(0, dtype=np.float64)
                d_first_next = np.empty(0, dtype=np.float64)

            # Boundary case for j = n - 1 (end of the open tour)
            if return_to_origin:
                d_last_end = np.hypot(last_ends[-1, 0] - origin[0], last_ends[-1, 1] - origin[1])
                d_first_end = np.hypot(first_start[0] - origin[0], first_start[1] - origin[1])
            else:
                d_last_end = 0.0
                d_first_end = 0.0

            old_costs = d_prev_first + np.append(d_last_next, d_last_end)
            new_costs = d_prev_last + np.append(d_first_next, d_first_end)

            gains = old_costs - new_costs
            best_offset = int(np.argmax(gains))

            if gains[best_offset] > 1e-9:
                j = i + 1 + best_offset

                refined_paths[i + 1 : j + 1] = [
                    p[::-1] for p in refined_paths[i + 1 : j + 1][::-1]
                ]

                old_starts_slice = starts[i + 1 : j + 1].copy()
                old_ends_slice = ends[i + 1 : j + 1].copy()
                starts[i + 1 : j + 1] = old_ends_slice[::-1]
                ends[i + 1 : j + 1] = old_starts_slice[::-1]

                improved = True

        if not improved:
            break

    return refined_paths


def merge_adjacent_paths(paths, max_gap: float):
    """
    Scala kolejne ścieżki, jeśli odległość między końcem poprzedniej a początkiem
    następnej nie przekracza `max_gap` (np. fizycznej szerokości stalówki w mm).
    """
    if not paths or max_gap <= 0.0:
        return [p.copy() for p in paths]

    merged = [paths[0].copy()]
    for next_path in paths[1:]:
        if len(next_path) == 0:
            continue
        gap = float(np.linalg.norm(next_path[0] - merged[-1][-1]))
        if gap <= max_gap:
            merged[-1] = np.vstack([merged[-1], next_path])
        else:
            merged.append(next_path.copy())
    return merged


def optimize_trajectory(
    paths,
    start_pos=(0.0, 0.0),
    return_to_origin=False,
    use_two_opt: bool = True,
):
    """
    Dwufazowy optymalizator trajektorii ATSP:
    1. Konstrukcja trasy algorytmem Najbliższego Sąsiada z odwracaniem końców.
    2. Opcjonalne przeszukiwanie lokalne 2-Opt (sterowane przez profil maszyny).
    """
    ordered_paths = knn(paths, start_pos=start_pos)
    if use_two_opt:
        ordered_paths = two_opt_refine(
            ordered_paths,
            start_pos=start_pos,
            return_to_origin=return_to_origin,
        )
    return ordered_paths


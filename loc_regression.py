#!/usr/env/python3
# -*- coding: utf-8 -*-
import argparse
import numpy as np

N_STEPS = 8
IMAGE_WIDTH = 320


def compute_locations(location_dir="locations", output_path="locations.npy"):
    delta_phi = 360 // N_STEPS
    locs = np.array(
        [np.load(f"{location_dir}/locations_{i * delta_phi:d}.npy") for i in range(N_STEPS)],
        dtype=np.float32,
    )
    print(locs.shape)

    z_values = locs[:, :, 0].copy()
    z_values[z_values == -1] = np.nan
    valid_z = np.isfinite(z_values).any(axis=0)
    z = np.full(locs.shape[1], np.nan, dtype=np.float32)
    z[valid_z] = np.nanmean(z_values[:, valid_z], axis=0)

    deviations = np.abs(z_values - z)
    indices_to_check = np.where(np.nansum(deviations, axis=0) / N_STEPS > 6)[0]
    for led_id in indices_to_check:
        valid = np.isfinite(z_values[:, led_id]) & (deviations[:, led_id] > 0)
        if np.any(valid):
            weights = 1 / deviations[valid, led_id] ** 2
            z[led_id] = np.average(z_values[valid, led_id], weights=weights)

    if np.any(valid_z):
        z[valid_z] = np.max(z[valid_z]) - z[valid_z]
    print("All nan ids:", np.where(~valid_z)[0])
    output = np.full((locs.shape[1], 3), np.nan, dtype=np.float32)
    output[:, 2] = z

    x = locs[:, :, 1].copy()
    x[x == -1] = np.nan
    x = x / (IMAGE_WIDTH / 2) - 1
    angles = np.deg2rad(delta_phi * np.arange(N_STEPS)).reshape((N_STEPS, 1))
    matrix = np.concatenate((np.cos(angles), -np.sin(angles)), axis=1)
    for led_id in range(locs.shape[1]):
        observed = np.isfinite(x[:, led_id])
        if np.count_nonzero(observed) < 2 or np.linalg.matrix_rank(matrix[observed]) < 2:
            continue
        position, _, _, _ = np.linalg.lstsq(matrix[observed], x[observed, led_id], rcond=None)
        output[led_id, :2] = position * (IMAGE_WIDTH / 2)

    missing = np.where(~np.isfinite(output).all(axis=1))[0]
    print("Missing coordinates:", missing)
    if np.isfinite(output).any():
        mean = np.nanmean(output, axis=0)
        print(f"Avg x: {mean[0]:.2f}\nAvg y: {mean[1]:.2f}\nAvg z: {mean[2]:.2f}")
    np.save(output_path, output)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--locations", default="locations")
    parser.add_argument("--output", default="locations.npy")
    args = parser.parse_args()
    compute_locations(args.locations, args.output)

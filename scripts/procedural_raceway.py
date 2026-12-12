# procedural_raceway.py - Autonomous 3D Procedural Raceway Track Generator for V6
import math
import numpy as np

class RacewayTrackGenerator:
    def __init__(self, num_points: int = 16, track_radius: float = 120.0, track_width: float = 14.0):
        self.num_points = num_points
        self.track_radius = track_radius
        self.track_width = track_width
        self.waypoints = []

    def generate_circuit(self, seed: int = 42):
        np.random.seed(seed)
        angles = np.linspace(0, 2 * math.pi, self.num_points, endpoint=False)
        self.waypoints = []
        for i, theta in enumerate(angles):
            radius_noise = np.random.uniform(-25.0, 25.0)
            r = self.track_radius + radius_noise
            x = r * math.cos(theta)
            z = r * math.sin(theta)
            y = 2.5 * math.sin(theta * 3.0)
            self.waypoints.append((float(x), float(y), float(z)))
        return self.waypoints

    def calculate_total_length(self):
        if len(self.waypoints) < 2:
            return 0.0
        total = 0.0
        for i in range(len(self.waypoints)):
            p1 = self.waypoints[i]
            p2 = self.waypoints[(i + 1) % len(self.waypoints)]
            total += math.sqrt((p2[0]-p1[0])**2 + (p2[1]-p1[1])**2 + (p2[2]-p1[2])**2)
        return total

def _verify():
    gen = RacewayTrackGenerator(num_points=24, track_radius=150.0)
    pts = gen.generate_circuit(seed=1337)
    assert len(pts) == 24, "Incorrect waypoint count"
    length = gen.calculate_total_length()
    assert length > 600.0, "Circuit length too small"
    print(f"Raceway Generator Verified: 24 Waypoints, Total Length: {length:.1f} m")

if __name__ == "__main__":
    _verify()

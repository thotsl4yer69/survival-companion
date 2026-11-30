// Ration scoop: a cylinder cup whose inside volume equals volume_ml (inside height = 0.6 x diameter).
volume_ml = 125; handle = 90; wall = 2;
$fn = 96;
V = volume_ml * 1000;                     // mm3
d = pow(V / (0.15 * PI), 1 / 3);          // V = PI/4 * d^2 * 0.6 d
hgt = 0.6 * d;
floor_t = 2.4;
hx = d / 2 + min(handle, 212 - d - wall) - 8;      // whole scoop stays within a 220 mm bed
difference() {
  union() {
    cylinder(h = floor_t + hgt, d = d + 2 * wall);
    hull() {
      translate([d / 2 - 1, -8, 0]) cube([1, 16, 6]);
      translate([hx, 0, 0]) cylinder(h = 6, d = 16);
    }
    hull() {                                                         // web: handle to cup wall
      translate([d / 2 - 2, -2, 0]) cube([2, 4, floor_t + hgt * 0.7]);
      translate([d / 2 + min(30, handle * 0.4), -2, 0]) cube([1, 4, 6]);
    }
  }
  translate([0, 0, floor_t]) cylinder(h = hgt + 1, d = d);
  translate([hx, 0, -1]) cylinder(h = 8, d = 6);
}

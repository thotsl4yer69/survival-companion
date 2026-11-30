// Battery caddy: 2D pocket grid extruded over a solid floor (fast to render at any size).
cell_d = 14.5; rows = 2; cols = 4; depth = 20;
$fn = 40;
R = max(1, round(rows)); C = max(1, round(cols));
hole = cell_d + 0.6; wall = 1.6; m = 3.2; floor_t = 1.6;
pitch = hole + wall;
L = C * pitch + 2 * m - wall; W = R * pitch + 2 * m - wall;
module body() { offset(r = 3) offset(delta = -3) square([L, W]); }
union() {
  linear_extrude(floor_t) body();
  translate([0, 0, floor_t - 0.01]) linear_extrude(depth) difference() {
    body();
    for (r = [0 : R - 1], c = [0 : C - 1]) translate([m - wall / 2 + pitch * (c + 0.5), m - wall / 2 + pitch * (r + 0.5)]) circle(d = hole);
  }
}

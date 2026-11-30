// Project box: base (part = 0) and lid (part = 1). M3 self-tapping screws into 2.6 mm pilot holes in the corner posts.
inner_l = 80; inner_w = 50; inner_h = 30; wall = 2.4; gland_d = 12.5; part = 0;
$fn = 40;
floor_t = 2.4; lid_t = 2.4; post_d = 7; pilot = 2.6; clear = 0.3; lip_h = 3;
ol = inner_l + 2 * wall; ow = inner_w + 2 * wall;
module rr(l, w, r) { offset(r = r) offset(delta = -r) square([l, w], center = true); }
posts = [for (sx = [-1, 1], sy = [-1, 1]) [sx * (inner_l / 2 - post_d / 2 + 0.6), sy * (inner_w / 2 - post_d / 2 + 0.6)]];
g = min(gland_d, inner_h - 6, inner_w - 2 * post_d - 2);
if (part == 0) {
  difference() {
    union() {
      difference() {
        linear_extrude(floor_t + inner_h) rr(ol, ow, 3 + wall);
        translate([0, 0, floor_t]) linear_extrude(inner_h + 1) rr(inner_l, inner_w, 3);
      }
      for (p = posts) translate([p[0], p[1], 0]) cylinder(h = floor_t + inner_h, d = post_d);
    }
    for (p = posts) translate([p[0], p[1], floor_t + 1]) cylinder(h = inner_h + 1, d = pilot);
    if (g >= 3) translate([ol / 2 - wall - 1, 0, floor_t + inner_h / 2]) rotate([0, 90, 0]) cylinder(h = wall + 2, d = g);
  }
} else {
  difference() {
    union() {
      linear_extrude(lid_t) rr(ol, ow, 3 + wall);
      translate([0, 0, lid_t - 0.01]) linear_extrude(lip_h) difference() {
        rr(inner_l - 2 * clear, inner_w - 2 * clear, 3);
        rr(inner_l - 2 * clear - 3.2, inner_w - 2 * clear - 3.2, 2);
        for (p = posts) translate(p) circle(d = post_d + 1.2);
      }
    }
    for (p = posts) translate([p[0], p[1], 0]) {
      translate([0, 0, -1]) cylinder(h = lid_t + lip_h + 2, d = 3.4);
      translate([0, 0, -0.01]) cylinder(h = 1.5, d1 = 6.4, d2 = 3.4);
    }
  }
}

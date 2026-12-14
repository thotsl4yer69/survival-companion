// Netting needle (part = 0) and mesh gauge (part = 1). The gauge width is half the stretched mesh;
// the needle is a little narrower than the gauge so it passes through.
mesh_mm = 50; length = 170; thickness = 3; part = 0;
$fn = 40;
gauge_w = mesh_mm / 2;
w = min(max(8, gauge_w - 3), 26);
if (part == 0) {
  win_l = length * 0.32; win_w = w * 0.5;
  tip = w * 1.4;
  prong_w = max(1.6, win_w * 0.36);
  linear_extrude(thickness) union() {
    difference() {
      hull() { translate([tip, -w / 2]) square([length - tip, w]); translate([0, 0]) circle(d = 1.2); }
      translate([tip + 2, -win_w / 2]) offset(r = win_w / 2 - 0.01) offset(delta = -(win_w / 2 - 0.01)) square([win_l, win_w]);   // window
      translate([length - w * 0.9, 0]) offset(r = w * 0.2) offset(delta = -w * 0.2) square([w * 2, w * 0.5], center = true);    // tail notch
    }
    // the prong: from the back of the window towards the tip, stopping 2 mm short so line slides on
    translate([tip + 4, -prong_w / 2]) square([win_l - 2, prong_w]);
    translate([tip + 4, 0]) circle(d = prong_w);
  }
} else {
  linear_extrude(thickness) difference() {
    offset(r = 3) offset(delta = -3) square([max(100, length * 0.6), gauge_w]);
    translate([max(100, length * 0.6) - 8, gauge_w / 2]) circle(d = min(5, gauge_w * 0.4));
  }
}

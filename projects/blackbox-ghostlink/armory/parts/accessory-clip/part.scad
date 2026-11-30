// D clip with a cantilever gate that rests under the opposite lip.
size = 50; thickness = 6;
$fn = 64;
bar = max(4, size * 0.1);
w = size * 0.6;
gate_t = max(1.2, bar * 0.3);
x0 = -size * 0.05;
module dshape(l, wd) { hull() { translate([-l / 2 + wd / 2, 0]) circle(d = wd); translate([l / 2 - wd / 2, 0]) circle(d = wd); } }
linear_extrude(thickness) union() {
  difference() {
    dshape(size, w);
    dshape(size - 2 * bar, w - 2 * bar);
    translate([x0, w / 2 - bar - 1]) square([size * 0.32, bar + 2]);              // gate opening
  }
  translate([x0 - 0.5, w / 2 - bar / 2]) rotate(-14) translate([0, -gate_t / 2]) square([size * 0.36, gate_t]);   // gate
}

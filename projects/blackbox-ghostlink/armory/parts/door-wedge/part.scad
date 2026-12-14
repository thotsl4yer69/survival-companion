// Wedge, modelled lying on its side: sawtooth slope profile extruded by the width.
length = 120; height = 25; width = 40;
k = max(4, floor(length / 10));
n = [height - 1, length] / norm([height - 1, length]);
pts = [for (i = [0 : 2 * k]) let(t = i / (2 * k), p = [length * (1 - t), 1 + (height - 1) * t]) (i % 2 == 1) ? p + n * 1.4 : p];
difference() {
  linear_extrude(width) polygon(concat([[0, 0], [length, 0]], pts));
  translate([height * 0.45, height * 0.42, -1]) cylinder(h = width + 2, d = min(6, height * 0.35), $fn = 32);
}

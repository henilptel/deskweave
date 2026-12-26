p = "scripts/gnome-desktop-test.py"; s = open(p).read(); a = '    wait("second link", linked)\n'; assert s.count(a) == 1
s = s.replace(a, a + "    trial(env, a, id_b)\n    return\n").replace("\ndef main():\n", "\nimport desktop_test\n" + open("clk/gnome.py").read() + "\n\ndef main():\n", 1)
open(p, "w").write(s)

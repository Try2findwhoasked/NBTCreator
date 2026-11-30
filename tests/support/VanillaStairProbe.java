// Optional probe for the official Minecraft Java 1.20.1 server classes.
// Reads tab-separated id, centre, north, east, south, west. A dry stair is
// material,facing,half,shape. '-' is a non-stair neighbour.
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.io.PrintStream;
import java.lang.reflect.Method;
import java.lang.reflect.Proxy;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.Map;

class VanillaStairProbe {
    public static void main(String[] args) throws Exception {
        PrintStream output = System.out;
        // Mojang's bundled 1.20.1 server mappings supply these symbols.
        Class.forName("aa").getMethod("a").invoke(null); // SharedConstants.tryDetectVersion
        Class.forName("acs").getMethod("a").invoke(null); // Bootstrap.bootStrap
        Class<?> stairs = Class.forName("cxh");
        Class<?> level = Class.forName("cmn");
        Class<?> pos = Class.forName("gu");
        Class<?> state = Class.forName("dcb");
        Class<?> property = Class.forName("dde");
        Class<?> direction = Class.forName("ha");
        Method update = stairs.getMethod("a", state, direction, state, level, pos, pos);
        Method get = state.getMethod("c", property);
        Method block = state.getMethod("b");
        Object shape = stairs.getField("c").get(null);
        Object registry = Class.forName("jb").getField("f").get(null); // BuiltInRegistries.BLOCK
        Object lookup = Class.forName("hr").getMethod("p").invoke(registry);
        Method parse = Class.forName("fg").getMethod("a", Class.forName("hg"), String.class, boolean.class);
        Method readState = Class.forName("fg$a").getMethod("a");
        Object air = readState.invoke(parse.invoke(null, lookup, "minecraft:air", false));
        Object north = enumValue(direction, "north");
        var constructor = pos.getConstructor(int.class, int.class, int.class);
        Object centre = constructor.newInstance(0, 0, 0);
        Object[] points = {constructor.newInstance(0, 0, -1), constructor.newInstance(1, 0, 0),
                           constructor.newInstance(0, 0, 1), constructor.newInstance(-1, 0, 0)};
        Map<String, Object> states = new HashMap<>();
        states.put("-", air);
        var input = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
        for (String line; (line = input.readLine()) != null;) {
            String[] row = line.split("\t");
            if (row.length != 6) throw new IllegalArgumentException("Expected five states for " + row[0]);
            for (int i = 1; i < row.length; i++) {
                if (states.containsKey(row[i])) continue;
                String[] parts = row[i].split(",");
                if (parts.length != 4) throw new IllegalArgumentException("Invalid stair state " + row[i]);
                String name = "minecraft:" + parts[0] + "_stairs[facing=" + parts[1] + ",half=" + parts[2]
                    + ",shape=" + parts[3] + ",waterlogged=false]";
                Object value = readState.invoke(parse.invoke(null, lookup, name, false));
                if (!stairs.isInstance(block.invoke(value))) throw new IllegalArgumentException("Expected stairs " + name);
                states.put(row[i], value);
            }
            Map<Object, Object> neighbours = new HashMap<>();
            for (int i = 0; i < points.length; i++) neighbours.put(points[i], states.get(row[i+2]));
            Object world = Proxy.newProxyInstance(level.getClassLoader(), new Class<?>[] {level},
                (proxy, method, parameters) -> {
                    if (method.getName().equals("a_") && parameters.length == 1)
                        return neighbours.getOrDefault(parameters[0], air);
                    throw new UnsupportedOperationException(method.toString());
                });
            Object fixed = update.invoke(block.invoke(states.get(row[1])), states.get(row[1]),
                                         north, neighbours.get(points[0]),
                                         world, centre, points[0]);
            output.println(row[0] + "\t" + get.invoke(fixed, shape));
        }
    }

    private static Object enumValue(Class<?> type, String name) {
        for (Object value : type.getEnumConstants()) {
            if (value.toString().equals(name)) return value;
        }
        throw new IllegalArgumentException(type.getName() + " has no value " + name);
    }
}

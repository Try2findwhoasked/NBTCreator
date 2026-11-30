/* Read exact dry-state collision boxes through Minecraft Java 1.20.1.
 * Each stdin row is x, y, z, canonical block state, separated by tabs.
 * Each output row contains the same coordinate followed by local AABBs.
 */
import com.google.gson.JsonParser;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.io.PrintStream;
import java.lang.reflect.Field;
import java.lang.reflect.InvocationHandler;
import java.lang.reflect.Proxy;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

class VanillaCollisionProbe {
    public static void main(String[] args) throws Exception {
        PrintStream output = System.out;
        Class.forName("aa").getMethod("a").invoke(null); // SharedConstants.tryDetectVersion
        Class.forName("acs").getMethod("a").invoke(null); // Bootstrap.bootStrap

        boolean checkConnections = args.length == 1 && args[0].equals("--pane-updates");
        boolean checkFences = args.length == 1 && args[0].equals("--fence-updates");
        boolean checkWalls = args.length == 1 && args[0].equals("--wall-updates");
        boolean checkLanterns = args.length == 1 && args[0].equals("--lantern-survival");
        boolean outline = args.length == 1 && args[0].equals("--outline");
        boolean rays = args.length == 1 && args[0].equals("--rays");
        if (args.length != (checkConnections || checkFences || checkWalls || checkLanterns || outline || rays ? 1 : 0)) {
            throw new IllegalArgumentException("Unexpected probe option");
        }
        Class<?> pos = Class.forName("gu");
        Class<?> blockGetter = Class.forName("cls"); // BlockGetter
        Class<?> getter = (checkConnections || checkFences || checkWalls) ? Class.forName("cmn") // LevelAccessor
            : checkLanterns ? Class.forName("cmp") : blockGetter; // LevelReader or BlockGetter
        Class<?> state = Class.forName("dcb");
        Class<?> shape = Class.forName("efb");
        Class<?> aabb = Class.forName("eed");
        Object registry = Class.forName("jb").getField("f").get(null); // BuiltInRegistries.BLOCK
        if (checkFences) loadFenceTags(registry);
        if (checkWalls) loadWallTags(registry);
        Object lookup = Class.forName("hr").getMethod("p").invoke(registry); // Registry.asLookup
        var parse = Class.forName("fg").getMethod("a", Class.forName("hg"), String.class, boolean.class);
        var readState = Class.forName("fg$a").getMethod("a"); // BlockResult.blockState
        var geometry = state.getMethod(outline ? "j" : "k", blockGetter, pos); // getShape or getCollisionShape
        var fluid = state.getMethod("u");
        var boxes = shape.getMethod("d"); // VoxelShape.toAabbs
        var coordinate = pos.getConstructor(int.class, int.class, int.class);

        Field[] bounds = new Field[6];
        for (int i = 0; i < bounds.length; i++) {
            bounds[i] = aabb.getField(String.valueOf((char) ('a' + i)));
        }
        Object air = readState.invoke(parse.invoke(null, lookup, "minecraft:air", false));
        Map<String, Object> palette = new HashMap<>();
        Map<Object, Object> blocks = new LinkedHashMap<>();
        Map<Object, String> coordinates = new HashMap<>();
        List<String[]> queries = new ArrayList<>();
        var input = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
        for (String line; (line = input.readLine()) != null;) {
            String[] row = line.split("\t", -1);
            if (rays && row.length == 8 && row[0].equals("ray")) {
                queries.add(row);
                continue;
            }
            if (row.length != 4) throw new IllegalArgumentException("Expected coordinates and a block state");
            Object position = coordinate.newInstance(Integer.parseInt(row[0]), Integer.parseInt(row[1]),
                                                     Integer.parseInt(row[2]));
            String name = row[3];
            if (!palette.containsKey(name)) {
                palette.put(name, readState.invoke(parse.invoke(null, lookup, name, false)));
            }
            if (blocks.put(position, palette.get(name)) != null) {
                throw new IllegalArgumentException("Duplicate position: " + position);
            }
            coordinates.put(position, String.join("\t", row[0], row[1], row[2]));
        }

        Object model = Proxy.newProxyInstance(getter.getClassLoader(), new Class<?>[] {getter},
            (proxy, method, parameters) -> switch (method.getName()) {
                case "a_" -> blocks.getOrDefault(parameters[0], air);
                case "b_" -> fluid.invoke(blocks.getOrDefault(parameters[0], air));
                case "c_" -> null;
                case "C_" -> -64;
                case "D_" -> 384;
                default -> {
                    if (method.isDefault()) yield InvocationHandler.invokeDefault(proxy, method, parameters);
                    throw new UnsupportedOperationException(method.toString());
                }
            });

        if (rays) {
            checkRays(output, model, getter, pos, queries);
            return;
        }
        if (checkConnections || checkFences) {
            Class<?> family = Class.forName(checkFences ? "csh" : "ctl");
            checkConnectorUpdates(output, model, getter, pos, state, air, blocks, coordinates, family);
            return;
        }
        if (checkWalls) {
            checkWallUpdates(output, model, getter, pos, state, air, blocks, coordinates);
            return;
        }
        if (checkLanterns) {
            checkLanternSurvival(output, model, getter, pos, state, blocks, coordinates);
            return;
        }

        for (var entry : blocks.entrySet()) {
            Object position = entry.getKey();
            Object voxelShape = geometry.invoke(entry.getValue(), model, position);
            StringBuilder row = new StringBuilder(coordinates.get(position));
            for (Object box : (List<?>) boxes.invoke(voxelShape)) {
                for (Field bound : bounds) row.append('\t').append(bound.getDouble(box));
            }
            output.println(row);
        }
    }



    private static void checkRays(PrintStream output, Object model, Class<?> getter, Class<?> pos,
                                  List<String[]> rays) throws Exception {
        Class<?> vector = Class.forName("eei");
        Class<?> context = Class.forName("clv");
        Class<?> blockMode = Class.forName("clv$a");
        Class<?> fluidMode = Class.forName("clv$b");
        Class<?> hit = Class.forName("eee");
        var makeVector = vector.getConstructor(double.class, double.class, double.class);
        var makeContext = context.getConstructor(vector, vector, blockMode, fluidMode, Class.forName("bfj"));
        var cast = getter.getMethod("a", context); // BlockGetter.clip
        Object outline = blockMode.getField("b").get(null);
        Object noFluids = fluidMode.getField("a").get(null);
        Object block = Class.forName("eeg$a").getField("b").get(null);
        Class<?> entityType = Class.forName("bfn");
        Object armorStand = Class.forName("bux").getConstructor(entityType, Class.forName("cmm"))
            .newInstance(entityType.getField("d").get(null), null);
        for (String[] row : rays) {
            double[] coords = new double[6];
            for (int i = 0; i < coords.length; ++i) {
                coords[i] = Double.parseDouble(row[i + 2]);
            }
            Object start = makeVector.newInstance(coords[0], coords[1], coords[2]);
            Object end = makeVector.newInstance(coords[3], coords[4], coords[5]);
            Object trace = cast.invoke(model, makeContext.newInstance(start, end, outline, noFluids, armorStand));
            if (hit.getMethod("c").invoke(trace) != block) {
                output.println(row[1] + "\tmiss");
                continue;
            }
            Object p = hit.getMethod("a").invoke(trace);
            Object direction = hit.getMethod("b").invoke(trace);
            Object point = hit.getMethod("e").invoke(trace);
            output.printf(java.util.Locale.ROOT, "%s\t%s\t%s\t%s\t%s\t%.10f\t%.10f\t%.10f%n",
                row[1], pos.getMethod("u").invoke(p), pos.getMethod("v").invoke(p), pos.getMethod("w").invoke(p),
                direction, vector.getField("c").getDouble(point), vector.getField("d").getDouble(point),
                vector.getField("e").getDouble(point));
        }
    }

    private static void checkLanternSurvival(PrintStream output, Object model, Class<?> reader,
                                             Class<?> pos, Class<?> state, Map<Object, Object> blocks,
                                             Map<Object, String> coordinates) throws Exception {
        var survive = state.getMethod("a", reader, pos); // BlockStateBase.canSurvive
        var getBlock = state.getMethod("b");
        Class<?> lantern = Class.forName("ctr");
        for (var entry : blocks.entrySet()) {
            Object value = entry.getValue();
            if (lantern.isInstance(getBlock.invoke(value))) {
                Object position = entry.getKey();
                output.println(coordinates.get(position) + "\t" + survive.invoke(value, model, position));
            }
        }
    }


    private static void loadFenceTags(Object registry) throws Exception {
        // The minimal probe has no world loader. Bind the two fence tags from
        // the server jar's vanilla data pack before replaying FenceBlock.
        Class<?> r = Class.forName("hr");
        Class<?> key = Class.forName("acp");
        Class<?> location = Class.forName("acq");
        Class<?> tags = Class.forName("amw");
        Object registryKey = r.getMethod("c").invoke(registry);
        var createKey = key.getMethod("a", key, location);
        var makeLocation = location.getConstructor(String.class);
        var getHolder = r.getMethod("f", key);
        var bound = new HashMap<Object, List<Object>>();
        Object wooden = tags.getField("k").get(null);
        for (String name : List.of("wooden_fences", "fences")) {
            List<Object> holders = new ArrayList<>();
            try (var json = tags.getResourceAsStream("/data/minecraft/tags/blocks/" + name + ".json")) {
                if (json == null) throw new IllegalStateException("Missing vanilla block tag " + name);
                var entries = JsonParser.parseReader(new InputStreamReader(json, StandardCharsets.UTF_8))
                    .getAsJsonObject().getAsJsonArray("values");
                for (var entry : entries) {
                    String value = entry.getAsString();
                    if (value.equals("#minecraft:wooden_fences") && name.equals("fences")) {
                        holders.addAll(bound.get(wooden));
                    } else {
                        Object id = createKey.invoke(null, registryKey, makeLocation.newInstance(value));
                        holders.add(getHolder.invoke(registry, id));
                    }
                }
            }
            bound.put(name.equals("wooden_fences") ? wooden : tags.getField("S").get(null), holders);
        }
        r.getMethod("a", Map.class).invoke(registry, bound);
    }

    private static List<Object> blockTag(Object registry, Object registryKey, String name) throws Exception {
        Class<?> registryClass = Class.forName("hr");
        Class<?> key = Class.forName("acp");
        Class<?> location = Class.forName("acq");
        var createKey = key.getMethod("a", key, location);
        var makeLocation = location.getConstructor(String.class);
        var getHolder = registryClass.getMethod("f", key);
        List<Object> holders = new ArrayList<>();
        try (var stream = registryClass.getResourceAsStream("/data/minecraft/tags/blocks/" + name + ".json")) {
            if (stream == null) throw new IllegalStateException("Missing native block tag " + name);
            var entries = JsonParser.parseReader(new InputStreamReader(stream, StandardCharsets.UTF_8))
                .getAsJsonObject().getAsJsonArray("values");
            for (var entry : entries) {
                String value = entry.getAsString();
                if (value.startsWith("#minecraft:")) {
                    holders.addAll(blockTag(registry, registryKey, value.substring(11)));
                } else {
                    Object id = createKey.invoke(null, registryKey, makeLocation.newInstance(value));
                    holders.add(getHolder.invoke(registry, id));
                }
            }
        }
        return holders;
    }

    private static void loadWallTags(Object registry) throws Exception {
        Class<?> r = Class.forName("hr");
        Class<?> tags = Class.forName("amw");
        Object key = r.getMethod("c").invoke(registry);
        var bound = Map.of(tags.getField("L").get(null), blockTag(registry, key, "walls"),
                           tags.getField("aM").get(null), blockTag(registry, key, "wall_post_override"));
        r.getMethod("a", Map.class).invoke(registry, bound);
    }

    private static void checkWallUpdates(PrintStream output, Object model, Class<?> getter, Class<?> pos,
                                         Class<?> state, Object air, Map<Object,Object> blocks,
                                         Map<Object,String> coordinates) throws Exception {
        Class<?> wall = Class.forName("cyj");
        Class<?> direction = Class.forName("ha");
        var move = pos.getMethod("a", direction);
        var update = state.getMethod("a", direction, state, getter, pos, pos);
        var getBlock = state.getMethod("b");
        var read = state.getMethod("c", Class.forName("dde"));
        String[] fields = {"c","b","d","e","a"};
        List<String> sides = List.of("north","east","south","west","up");
        for (var entry : blocks.entrySet()) {
            Object next = entry.getValue();
            if (!wall.isInstance(getBlock.invoke(next))) continue;
            Object center = entry.getKey();
            for (String side : sides) {
                Object facing = java.util.Arrays.stream(direction.getEnumConstants())
                    .filter(value -> value.toString().equals(side)).findFirst().orElseThrow();
                Object neighbor = move.invoke(center,facing);
                next = update.invoke(next,facing,blocks.getOrDefault(neighbor,air),model,center,neighbor);
            }
            StringBuilder row = new StringBuilder(coordinates.get(center));
            for (String field : fields) row.append('\t').append(read.invoke(next,wall.getField(field).get(null)));
            output.println(row);
        }
    }

    private static void checkConnectorUpdates(PrintStream output, Object model, Class<?> getter, Class<?> pos,
                                              Class<?> state, Object air, Map<Object, Object> blocks,
                                              Map<Object, String> coordinates, Class<?> family) throws Exception {
        Class<?> direction = Class.forName("ha");
        Class<?> properties = Class.forName("crf");
        var update = state.getMethod("a", direction, state, getter, pos, pos);
        var block = state.getMethod("b");
        var relative = pos.getMethod("a", direction);
        var readProperty = state.getMethod("c", Class.forName("dde"));
        List<String> sides = List.of("north", "east", "south", "west");
        Object[] facing = new Object[sides.size()];
        Object[] fields = new Object[sides.size()];
        for (int i = 0; i < sides.size(); i++) {
            final String side = sides.get(i);
            facing[i] = java.util.Arrays.stream(direction.getEnumConstants())
                .filter(value -> value.toString().equals(side)).findFirst().orElseThrow();
            fields[i] = properties.getField(String.valueOf((char) ('a' + i))).get(null);
        }
        for (var entry : blocks.entrySet()) {
            Object value = entry.getValue();
            if (!family.isInstance(block.invoke(value))) continue;
            Object center = entry.getKey();
            StringBuilder row = new StringBuilder(coordinates.get(center));
            for (int i = 0; i < sides.size(); i++) {
                Object neighbour = relative.invoke(center, facing[i]);
                Object result = update.invoke(value, facing[i], blocks.getOrDefault(neighbour, air),
                                              model, center, neighbour);
                row.append('\t').append(readProperty.invoke(result, fields[i]));
            }
            output.println(row);
        }
    }
}

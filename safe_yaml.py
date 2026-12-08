'''Safe YAML with bounded graph expansion before object construction.'''
import yaml

class BoundedLoader(yaml.SafeLoader):
    def __init__(self, stream):
        super().__init__(stream)
        self.depth = 0
        self.nodes = 0

    def compose_node(self, parent, index):
        self.depth += 1
        self.nodes += 1
        if self.depth > 64 or self.nodes > 200000:
            raise ValueError('YAML nesting or node count exceeds the import limit')
        try:
            return super().compose_node(parent, index)
        finally:
            self.depth -= 1

class StrictImportLoader(BoundedLoader):
    def construct_mapping(self, node, deep=False):
        keys = set()
        for key, _ in node.value:
            if key.tag == 'tag:yaml.org,2002:merge':
                continue
            value = self.construct_object(key, deep=deep)
            try:
                if value in keys:
                    raise ValueError('Duplicate YAML keys are not supported')
                keys.add(value)
            except TypeError:
                raise ValueError('Unsupported YAML key') from None
        return super().construct_mapping(node, deep=deep)


def load(text, strict_import=False):
    loader = StrictImportLoader(text) if strict_import else BoundedLoader(text)
    try:
        node = loader.get_single_node()
        if node is None:
            return None
        memo, visiting = {}, set()
        def cost(n):
            identity = id(n)
            if identity in visiting:
                raise ValueError('Recursive YAML aliases are not allowed')
            if identity in memo:
                return memo[identity]
            visiting.add(identity)
            if strict_import and isinstance(n, yaml.ScalarNode) and n.tag == 'tag:yaml.org,2002:bool' and n.value.lower() not in ('true', 'false'):
                raise ValueError('Ambiguous YAML boolean value')
            total, depth = 1, 1
            children = ([part for pair in n.value for part in pair] if isinstance(n, yaml.MappingNode)
                        else n.value if isinstance(n, yaml.SequenceNode) else [])
            for child in children:
                size, height = cost(child)
                total += size
                depth = max(depth, height + 1)
                if total > 200000 or depth > 64:
                    raise ValueError('YAML alias expansion exceeds the import limit')
            visiting.remove(identity)
            memo[identity] = total, depth
            return total, depth
        cost(node)
        return loader.construct_document(node)
    finally:
        loader.dispose()

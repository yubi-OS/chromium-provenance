"""Static AST guard: quarantine call sites are only under an explicit repair phase."""
import ast,unittest
from pathlib import Path
class RepairOnly(unittest.TestCase):
    def test_no_implicit_repair_in_build(self):
        src=Path(__file__).with_name("guarded_amd64_release.py")
        module=ast.parse(src.read_text());main=next(n for n in module.body if isinstance(n,ast.FunctionDef) and n.name=="main")
        parent={child:node for node in ast.walk(main) for child in ast.iter_child_nodes(node)}
        calls=[n for n in ast.walk(main) if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id.startswith("quarantine_zero_")]
        self.assertEqual(len(calls),2)
        for call in calls:
            ancestors=[];n=call
            while n in parent:n=parent[n];ancestors.append(n)
            self.assertTrue(any(isinstance(n,ast.If) and "repair-zero-" in ast.unparse(n.test) for n in ancestors))
            self.assertFalse(any(isinstance(n,ast.If) and ast.unparse(n.test)=="phase == 'build'" and call in ast.walk(ast.Module(body=n.body,type_ignores=[])) for n in ancestors))
if __name__=="__main__":unittest.main()

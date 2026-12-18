use std::cell::RefCell;
use std::rc::Rc;

/// A binary tree node, as used by the LeetCode problem definitions.
#[derive(Debug, PartialEq, Eq)]
pub struct TreeNode {
    /// Value stored in this node.
    pub val: i32,
    /// Left child, if any.
    pub left: Option<Rc<RefCell<TreeNode>>>,
    /// Right child, if any.
    pub right: Option<Rc<RefCell<TreeNode>>>,
}

impl TreeNode {
    /// Create a leaf node holding `val`.
    #[inline]
    pub fn new(val: i32) -> Self {
        TreeNode {
            val,
            left: None,
            right: None,
        }
    }
}

/// Build a tree from a level-order slice (LeetCode's own encoding), `None` = absent.
/// Used to write test inputs.
pub fn to_tree(vec: Vec<Option<i32>>) -> Option<Rc<RefCell<TreeNode>>> {
    use std::collections::VecDeque;
    let root_val = (*vec.first()?)?;
    let head = Rc::new(RefCell::new(TreeNode::new(root_val)));
    let mut queue = VecDeque::new();
    queue.push_back(Rc::clone(&head));

    for children in vec[1..].chunks(2) {
        let Some(parent) = queue.pop_front() else {
            break;
        };
        if let Some(v) = children[0] {
            let left = Rc::new(RefCell::new(TreeNode::new(v)));
            queue.push_back(Rc::clone(&left));
            parent.borrow_mut().left = Some(left);
        }
        if let Some(Some(v)) = children.get(1) {
            let right = Rc::new(RefCell::new(TreeNode::new(*v)));
            queue.push_back(Rc::clone(&right));
            parent.borrow_mut().right = Some(right);
        }
    }
    Some(head)
}

/// Build a `TreeNode` tree from a nested literal, e.g. `tree!(1, tree!(2), tree!(3))`.
#[macro_export]
macro_rules! tree {
    () => {
        None
    };
    ($($e:expr),*) => {
        {
            let vec = vec![$(stringify!($e)), *];
            let vec = vec.into_iter().map(|v| v.parse::<i32>().ok()).collect::<Vec<_>>();
            to_tree(vec)
        }
    };
    ($($e:expr,)*) => {(tree![$($e),*])};
}

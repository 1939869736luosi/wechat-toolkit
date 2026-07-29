# 微信数据库表结构参考

## 数据库分布

```
db_storage/
├── contact/
│   └── contact.db        # 联系人 + 群信息
├── session/
│   └── session.db        # 会话列表
├── message/
│   ├── message_0.db      # 消息（按 hash 分片）
│   ├── message_1.db
│   ├── ...
│   ├── message_N_fts.db  # 全文索引（不直接查询）
│   └── message_N_resource.db  # 资源索引（不直接查询）
├── group/
│   └── group.db          # 群成员
└── fav/
    └── fav.db            # 收藏
```

## contact.db

### contact 表
| 字段 | 类型 | 说明 |
|------|------|------|
| username | TEXT | wxid（wxid_xxx 或 xxx@chatroom） |
| nick_name | TEXT | 昵称 |
| remark | TEXT | 备注名 |
| head_img_url | TEXT | 头像 URL |
| type | INTEGER | 类型（个人/群/公众号） |

**群的识别**：`username LIKE '%@chatroom'`

## session.db

### SessionTable 表
| 字段 | 类型 | 说明 |
|------|------|------|
| username | TEXT | 会话对象 wxid |
| last_timestamp | INTEGER | 最后消息时间（Unix） |
| last_sender_display_name | TEXT | 最后发送人昵称 |
| summary | TEXT | 最后消息摘要 |
| sort_timestamp | INTEGER | 排序用时间戳 |
| is_hidden | INTEGER | 是否隐藏 |

## message_N.db

### Msg_{md5} 表
会话表名 = `Msg_` + `md5(chatroom_id)`，同一个会话可能分散在多个 `message_*.db` 中

| 字段 | 类型 | 说明 |
|------|------|------|
| create_time | INTEGER | 发送时间（Unix） |
| real_sender_id | INTEGER | 发送人 ID，可通过 Name2Id.rowid 还原 |
| message_content | TEXT | 消息内容。群聊通常含发送人前缀，私聊通常不含 |
| type | INTEGER | 消息类型 |

**群消息内容格式**：`wxid_xxx:\n实际消息内容`

### Name2Id 表
| 字段 | 类型 | 说明 |
|------|------|------|
| rowid | INTEGER | 发送人 ID，对应 `real_sender_id` |
| user_name | TEXT | 实际 wxid / 用户名 |

**私聊 sender 识别**：
- 当前账号的 `wxid` 可先在 Name2Id 中查到自己的 rowid
- 再用 `real_sender_id == 我的 rowid` 判断是否为自己发送
- 对方消息可通过 `real_sender_id -> Name2Id.user_name -> contact` 还原为昵称/备注

## group.db

### group_member 表
| 字段 | 类型 | 说明 |
|------|------|------|
| chatroom_id | TEXT | 群 ID |
| member_id | TEXT | 成员 wxid |
| display_name | TEXT | 群内昵称 |
